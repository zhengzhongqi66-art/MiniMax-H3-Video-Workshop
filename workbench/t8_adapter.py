"""Call an installed T8 provider. No T8 source, model or credentials are bundled."""
from __future__ import annotations

import importlib
import sys
import threading

from .prompt_optimizer import OptimizationError

_CLOUD_BUSY = threading.Lock()


def local_failure(error):
    """Explain local failures without conflating them with a remote channel outage."""
    reason=str(error).casefold()
    if 'truncated/interrupted' in reason:
        return '本地优化模型输出被截断或中断，未使用残缺提示词。请在 T8 配置中提高 local_max_tokens（最大输出），并确保 local_context_size（上下文）足够；未自动重试。'
    if 'no final answer' in reason:
        return '本地优化模型未返回最终回答。请检查 T8 的思考模式和最大输出限制；未自动重试。'
    if 'context budget is too small' in reason or 'exceed' in reason and 'context' in reason:
        return '本地优化模型上下文不足。请提高 T8 的 local_context_size（上下文），为原文、转换规则和输出共同预留空间；未自动重试。'
    if any(word in reason for word in ('out of memory','cudamalloc failed','failed to allocate')):
        return '本地优化模型加载或推理时内存／显存不足。请检查模型大小及 T8 的显存释放设置；未自动重试。'
    return '本地优化模型请求失败，未进入视频生成。具体原因见此错误的前置异常；未自动重试。'


def find_backend():
    import nodes
    cls = nodes.NODE_CLASS_MAPPINGS.get('MiniMaxH3PromptEnhancerT8')
    module = sys.modules.get(getattr(cls, '__module__', ''))
    if module is None or not all(callable(getattr(module, name, None)) for name in
                                 ('request_chat_completion', 'apply_chat_request_options',
                                  '_provider_config', '_resolve_llm_model', '_seedance_request_route_kwargs')):
        raise OptimizationError('未找到兼容的 T8 H3 Prompt Enhancer，请安装原版并重启 ComfyUI。')
    return module


class T8Backend:
    def __init__(self, config, check):
        self.module = find_backend()
        self.check = check
        self.config = config
        self.provider = importlib.import_module(self.module.__package__ + '.provider_config')
        m = self.module
        if config.get('provider') == getattr(self.provider, 'PROVIDER_STRATA', 'Strata'):
            raise OptimizationError('Strata 共享服务未提供受控显存卸载；此旁路请使用云端渠道或 T8 本地 GGUF。')
        try:
            self.options = self.provider.merge_provider_config({}, config, api_mode_map={
                self.provider.PROVIDER_SEEDANCE: m.SEEDANCE_API_MODE,
                self.provider.PROVIDER_WORKSHOP: m.AI_WORKSHOP_API_MODE,
                self.provider.PROVIDER_OPENAI: m.OPENAI_API_MODE,
                self.provider.PROVIDER_LOCAL: m.LOCAL_QWEN_API_MODE})
        except Exception:
            raise OptimizationError('T8 连接配置无效，请检查共享配置和本地凭据别名。') from None
        self.local = None
        mode = self.options.get('api_mode')
        try:
            if m.is_local_qwen_api_mode(mode):
                # Always release our local run before H3 sampling, independent of provider residency preference.
                values = {key: value for key, value in self.options.items() if key.startswith('local_')}
                values['local_unload_policy'] = m.LOCAL_UNLOAD_AFTER_RUN
                settings = m.local_qwen_settings(**values)
                self.local = m.LocalQwenProvider(settings, vision=False)
                self.api_key = self.url = self.model = ''
            else:
                self.api_key, self.url, _, _ = m._provider_config(mode, self.options.get('api_key', ''),
                                                                self.options.get('openai_base_url', ''))
                self.model = m._resolve_llm_model(mode, self.options.get('ai_workshop_model', ''),
                                                self.options.get('custom_model', ''))
        except Exception:
            self.close()
            raise OptimizationError('T8 渠道配置未就绪，请检查模型、服务地址或本地凭据。') from None

    def complete(self, messages):
        self.check()
        try:
            if self.local:
                # Reuse one model for every text in the preparation phase, then close before any H3 encoding.
                result = self.local.complete(messages, temperature=0.2, seed=0, require_complete=True)
            else:
                result = self._cloud_complete(messages)
        except OptimizationError:
            raise
        except Exception as error:
            self.check()  # Preserve ComfyUI's cancellation type rather than converting it to an error.
            if self.local:
                raise OptimizationError(local_failure(error)) from error
            raise OptimizationError('提示词优化请求失败或结果未确认；未自动重试，请检查 T8 渠道后重试。') from None
        self.check()
        return result

    def _cloud_complete(self, messages):
        if not _CLOUD_BUSY.acquire(blocking=False):
            raise OptimizationError('上一条优化请求仍在结束，请稍后重试。')
        done, cancelled = threading.Event(), threading.Event()
        outcome = {}
        m = self.module
        try:
            session = m.requests.Session()
        except BaseException:
            _CLOUD_BUSY.release()
            raise

        def run():
            try:
                if not cancelled.is_set():
                    payload = m.apply_chat_request_options(
                        {'model': self.model, 'messages': messages,
                         'stream': m._is_seedance_chat_endpoint(self.url)},
                        chat_url=self.url, temperature=0.2, options=self.options.get('provider_request_options'))
                    failure = lambda: OptimizationError('优化服务未返回完整文本，未自动重试。')
                    def http_error(response, attempt):
                        raise OptimizationError(f'优化服务返回 HTTP {int(response.status_code)}，请检查 T8 渠道设置。')
                    result = m.request_chat_completion(
                        session=session, url=self.url, api_key=self.api_key, payload=payload,
                        timeout=m.REQUEST_TIMEOUT, retry_delays=(), retryable_status_codes=frozenset(),
                        route_kwargs=lambda attempt, enabled: m._seedance_request_route_kwargs(self.url, attempt, False),
                        is_retryable_network_error=lambda error: False, sleep=lambda seconds: None,
                        network_error=lambda error, attempt, delays: failure(), http_error=http_error,
                        invalid_json_error=failure, missing_content_error=failure, empty_content_error=failure,
                        require_complete=True)
                    outcome['text'] = result.text
            except BaseException as error:
                outcome['error'] = error
            finally:
                try:session.close()
                finally:
                    _CLOUD_BUSY.release()
                    done.set()

        worker = threading.Thread(target=run, name='h3wb-text-optimization', daemon=True)
        try:worker.start()
        except BaseException:
            session.close()
            _CLOUD_BUSY.release()
            raise
        try:
            while not done.wait(0.05):
                self.check()
            self.check()
            if 'error' in outcome:
                raise outcome['error']
            return outcome.get('text', '')
        except BaseException:
            cancelled.set()
            session.close()
            # An already accepted cloud request may finish upstream; its late response is discarded.
            raise

    def close(self):
        if self.local:
            self.local.close(force=True)
