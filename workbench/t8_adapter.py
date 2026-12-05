"""Call an installed T8 provider. No T8 source, model or credentials are bundled."""
from __future__ import annotations

import hashlib
import importlib
import json
import sys
import threading
from pathlib import Path

from .prompt_optimizer import OptimizationError

_CLOUD_BUSY = threading.Lock()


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

    def identity(self):
        m = self.module
        # A digest is persisted, never the provider dict or its resolved credentials.
        root = Path(m.__file__).resolve().parent
        files = [root / name for name in ('nodes.py', 'provider_config.py', 'provider_transport.py',
                                          'local_qwen_provider.py', 'strata_provider.py', 'pyproject.toml')]
        code = hashlib.sha256(b''.join(p.read_bytes() for p in files if p.is_file())).hexdigest()
        runtime = None
        if self.local:
            provider_module = importlib.import_module(m.__package__ + '.local_qwen_provider')
            try:
                path = provider_module.resolve_model_path(self.local.settings.model_filename, label='local Qwen model')
                stat = Path(path).stat()
                runtime = {'model': str(path), 'size': stat.st_size, 'modified': stat.st_mtime_ns}
            except Exception:
                self.close()
                raise OptimizationError('T8 本地 GGUF 模型不可用，请检查共享配置。') from None
        value = json.dumps({'config': self.config, 'code': code, 'runtime': runtime,
                            'credential_hash': hashlib.sha256(self.options.get('api_key', '').encode()).hexdigest()},
                           ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(value.encode()).hexdigest()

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
        except Exception:
            self.check()  # Preserve ComfyUI's cancellation type rather than converting it to an error.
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
