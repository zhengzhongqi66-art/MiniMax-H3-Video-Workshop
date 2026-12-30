"""AutoLift regression tests: no external weights, no GPU and no model downloads."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_workbench_runtime as fixture
import torch
from safetensors.torch import save_file

from h3_workbench_test.workbench import http
from h3_workbench_test.workbench.project import default_project, normalize
from h3_workbench_test.vendor.av_runtime.selflift_runtime import h3_upscaler as lift
from h3_workbench_test.vendor.av_runtime.selflift_runtime import nodes as sampler


class AutoLiftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        paths = patch.object(lift, "_model_path", side_effect=lambda name: str(self.root / name))
        paths.start()
        self.addCleanup(paths.stop)
        self.previous_threads = torch.get_num_threads()
        torch.set_num_threads(1)
        self.addCleanup(torch.set_num_threads, self.previous_threads)
        self.two = lift.LatentResizer2D(32, 2, 2, 32, 32).eval()
        self.three = lift.LatentResizer3D(in_blocks=2, out_blocks=2, channels=32).eval()

    def test_probe_uses_structure_without_loading_models(self):
        two = {f"module.upscaler.{k}": v for k, v in self.two.state_dict().items()}
        save_file(two, self.root / "3D.safetensors")
        torch.save({"model": self.three.state_dict()}, self.root / "2D.pth")
        with patch.object(lift, "_load_model", side_effect=AssertionError("probe must be metadata-only")):
            info = http.upscaler_catalog(["3D.safetensors", "2D.pth"])
        self.assertEqual(info["3D.safetensors"], {"architecture": "2D", "sharpness": True})
        self.assertEqual(info["2D.pth"], {"architecture": "3D", "sharpness": False})
        self.assertFalse(hasattr(lift, "_model_cache"))

    def test_unmounted_weight_is_resolved_only_for_execution(self):
        name = "minimax_h3_latent_upscaler_2d_conv_v1_fp16.safetensors"
        path = self.root / name
        save_file(self.two.state_dict(), path)
        with patch.object(lift, "_model_path", return_value=None), \
             patch.object(lift.folder_paths, "get_full_path_or_raise", return_value=str(path)) as resolve:
            self.assertEqual(http.upscaler_catalog([name]), {})
            resolve.assert_not_called()
            self.assertEqual(lift.inspect_checkpoint(name)["architecture"], "2D")
            resolve.assert_called_once_with("latent_upscale_models", name)

    def test_reject_incompatible_mixed_missing_or_corrupt_models(self):
        name = "broken.safetensors"
        for bad in ({"conv_in.weight":torch.zeros(32, 3, 3, 3)},
                    {**self.two.state_dict(), **self.three.state_dict()},
                    {k:v for k,v in self.two.state_dict().items() if not k.startswith("temporal_blocks.")},
                    {k:v for k,v in self.two.state_dict().items() if k!="resizer.out_blocks.0.out_norm.weight"},
                    {"conv_in.weight":torch.zeros(32,24,3,3,3,dtype=torch.int8)}):
            save_file(bad, self.root / name)
            with self.assertRaises(ValueError):
                lift.inspect_checkpoint(name)
        (self.root / name).write_bytes(b"bad")
        self.assertEqual(http.upscaler_catalog([name])[name]["architecture"], "不兼容")

    def test_replaced_file_does_not_reuse_old_model(self):
        name = "same.safetensors"
        save_file(self.two.state_dict(), self.root / name)
        a = lift.inspect_checkpoint(name)
        save_file(self.three.state_dict(), self.root / name)
        b = lift.inspect_checkpoint(name)
        self.assertNotEqual(a["revision"], b["revision"])
        with self.assertRaisesRegex(ValueError, "变化"):
            lift._load_model(name, torch.device("cpu"), a["revision"])

    def test_legacy_backbone_and_non_tier_checkpoint(self):
        for legacy in (True, False):
            m = lift.LatentResizer2D(32, 1, 1, 32, 0, legacy=legacy).eval()
            kind, other = lift._build(m.state_dict())
            self.assertEqual(kind, "2D")
            self.assertEqual(other.tier_dim, 0)
            x = torch.randn(1,24,4,3,4)
            torch.testing.assert_close(m(x,(4,7)), other.eval()(x,(4,7),6))

    @torch.inference_mode()
    def test_temporal_boundary_chunking_and_non_integer_size(self):
        x = torch.randn(1,24,40,2,3)
        # The author zeroes all tier columns until a trained checkpoint is loaded.
        torch.nn.init.normal_(self.two.resizer.embed.linear[0].weight[:,64:],std=.02)
        for layer in self.two.modules():
            if isinstance(layer, (torch.nn.Conv2d,torch.nn.Conv3d)):
                torch.nn.init.normal_(layer.weight, std=.02)
        whole = self.two._full(x,(3,5),3)
        chunked = self.two(x,(3,5),3)
        split = self.two(x,(3,5),3,temporal_split=7)
        self.assertFalse(torch.equal(self.two(x,(3,5),1), chunked))
        self.assertEqual(tuple(chunked.shape), (1,24,40,3,5))
        torch.testing.assert_close(chunked, whole)
        torch.testing.assert_close(split[:,:,:7], self.two(x[:,:,:7],(3,5),3))
        torch.testing.assert_close(split[:,:,7:], whole[:,:,7:])

    @torch.inference_mode()
    def test_long_clip_through_patcher_and_public_lift(self):
        name = "test-long.safetensors"
        save_file(self.two.state_dict(), self.root / name)
        x = torch.randn(1, 24, 40, 2, 3)
        with patch.object(lift, "_unload_patcher", wraps=lift._unload_patcher) as unload:
            result = lift.learned_latent_lift(x,(4,6),name,device=torch.device("cpu"),sharpness=5)
        mean = torch.tensor(lift.LATENTS_MEAN).view(1,24,1,1,1)
        std = torch.tensor(lift.LATENTS_STD).view(1,24,1,1,1)
        ref = self.two._full((x-mean)/std, (4,6),5)*std+mean
        torch.testing.assert_close(result,ref)
        unload.assert_called_once()
        patcher = unload.call_args.args[0]
        self.assertFalse(any(entry.model is patcher for entry in lift.comfy.model_management.current_loaded_models))

    @torch.inference_mode()
    def test_rh_3d_ignores_tiers_and_releases_each_call(self):
        name = "three.safetensors"
        save_file(self.three.state_dict(), self.root / name)
        x = torch.randn(1, 24, 5, 2, 3)
        def run(tier):
            return lift.learned_latent_lift(x, (4,6), name, device=torch.device("cpu"),
                                            temporal_split=2, sharpness=tier)
        with patch.object(lift, "_unload_patcher", wraps=lift._unload_patcher) as unload:
            first, second = run(1), run(6)
        self.assertEqual(first.shape, (1, 24, 5, 4, 6))
        torch.testing.assert_close(first, second)
        self.assertEqual(unload.call_count, 2)
        self.assertIsNot(unload.call_args_list[0].args[0], unload.call_args_list[1].args[0])

    @torch.inference_mode()
    def test_rh_also_unloads_when_inference_fails(self):
        name = "two.safetensors"
        save_file(self.two.state_dict(), self.root / name)
        with patch.object(lift.LatentResizer2D, "forward", side_effect=RuntimeError("interrupted")), \
             patch.object(lift, "_unload_patcher", wraps=lift._unload_patcher) as unload:
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                lift.learned_latent_lift(torch.randn(1,24,4,2,3), (4,6), name, device=torch.device("cpu"))
        unload.assert_called_once()
        patcher = unload.call_args.args[0]
        self.assertFalse(any(entry.model is patcher for entry in lift.comfy.model_management.current_loaded_models))

    def test_public_selflift_transition_and_tier_propagation(self):
        x = torch.randn(1,24,4,2,3)
        def run(*args,latent_lifter,**kwargs):
            return latent_lifter(x,(4,6),2)
        with patch.object(sampler, "progressive_sample", side_effect=run), \
             patch.object(lift, "learned_latent_lift", return_value=x) as learned:
            sampler.SelfLiftH3Sampler().sample(None,None,None,None,None,None,None,42,1,
                    6,.5,0,.5,1,"any",sharpness=4,upscaler_revision="v")
            learned.assert_called_once_with(x,(4,6),"any",temporal_split=2,sharpness=4,expected_revision="v")

    def test_old_projects_and_strict_tier_range(self):
        p = default_project()
        del p["settings"]["upscaler_sharpness"]
        self.assertEqual(normalize(p)["settings"]["upscaler_sharpness"], 1)
        for value in [True,0,1.5,7]:
            p["settings"]["upscaler_sharpness"] = value
            with self.assertRaises(ValueError):
                normalize(p)

    def test_side_by_side_registration_and_port_contract(self):
        mappings = fixture.package.NODE_CLASS_MAPPINGS
        self.assertEqual(set(mappings), {"H3DirectorWorkbench","H3WorkbenchT8DispatchConfig"})
        node = mappings["H3DirectorWorkbench"]
        self.assertEqual(node.RETURN_NAMES,("video","images","audio","fps","frame_count","report"))
        self.assertEqual(set(node.INPUT_TYPES()["optional"]),
                         {"r2v_groups","selflift","sampler","sigmas","prompt_optimizer"})
        self.assertFalse(hasattr(sampler, "NODE_CLASS_MAPPINGS"))
        self.assertFalse(hasattr(sampler, "NODE_DISPLAY_NAME_MAPPINGS"))


class RHCatalogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from h3_workbench_test.workbench import http
        self.catalog = http
        patched = patch.multiple(http, _lift_metadata={}, _lift_task=None, _lift_expiry=0.0)
        patched.start()
        self.addCleanup(patched.stop)

    async def test_metadata_uses_one_background_scan_and_keeps_project_port_clean(self):
        import hashlib
        import json
        from h3_workbench_test.workbench import rh_platform
        node = fixture.package.NODE_CLASS_MAPPINGS["H3DirectorWorkbench"]
        info = {"architecture": "2D", "sharpness": True}
        async def worker(fn, timeout):
            return fn()
        with patch.object(rh_platform, "run_nfs_io", side_effect=worker) as io, \
             patch.object(self.catalog.folder_paths, "get_filename_list", return_value=["folder/test"]), \
             patch.object(self.catalog, "upscaler_catalog", return_value={"folder/test": info}):
            spec = node.INPUT_TYPES()["required"]["project_data"][1]
            self.assertTrue(spec["h3_lifts"]["pending"])
            self.assertNotIn("h3_lifts", json.loads(spec["default"]))
            node.INPUT_TYPES()
            await self.catalog._lift_task
            data = node.INPUT_TYPES()["required"]["project_data"][1]["h3_lifts"]
            self.assertEqual(data, {"models": {hashlib.sha256(b"folder/test").hexdigest(): info}, "pending": False})
            io.assert_awaited_once()

    async def test_unavailable_catalog_does_not_block_registration_or_trigger_retry_loop(self):
        from h3_workbench_test.workbench import rh_platform
        with patch.object(rh_platform, "run_nfs_io", side_effect=TimeoutError) as io:
            self.assertTrue(self.catalog.lift_metadata()["pending"])
            await self.catalog._lift_task
            self.assertEqual(self.catalog.lift_metadata(), {"models": {}, "pending": False})
            io.assert_awaited_once()
