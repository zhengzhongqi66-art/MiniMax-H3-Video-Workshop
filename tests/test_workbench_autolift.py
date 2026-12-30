"""AutoLift regression tests: no external weights, no GPU and no model downloads."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_workbench_runtime as fixture
import torch
from safetensors.torch import save_file

from h3_workbench_test.workbench.http import upscaler_catalog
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

    def test_probe_does_not_use_names_or_change_model_cache(self):
        two = {f"module.upscaler.{k}": v for k, v in self.two.state_dict().items()}
        save_file(two, self.root / "3D.safetensors")
        torch.save({"model": self.three.state_dict()}, self.root / "2D.pth")
        before = dict(lift._model_cache)
        info = upscaler_catalog(["3D.safetensors", "2D.pth"])
        self.assertEqual(info["3D.safetensors"], {"architecture": "2D", "sharpness": True})
        self.assertEqual(info["2D.pth"], {"architecture": "3D", "sharpness": False})
        self.assertEqual(before, lift._model_cache)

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
        self.assertEqual(upscaler_catalog([name])[name]["architecture"], "不兼容")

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
        with patch.dict(lift._model_cache, clear=True):
            result = lift.learned_latent_lift(x,(4,6),name,device=torch.device("cpu"),sharpness=5)
            mean = torch.tensor(lift.LATENTS_MEAN).view(1,24,1,1,1)
            std = torch.tensor(lift.LATENTS_STD).view(1,24,1,1,1)
            ref = self.two._full((x-mean)/std, (4,6),5)*std+mean
            torch.testing.assert_close(result,ref)
            self.assertEqual(len(lift._model_cache),1)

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
        from h3_workbench_test.workbench.t8_graph import adapt_prompt
        graph = {"prompt":{"a":{"class_type":"H3DirectorWorkbenchAutoLift","inputs":{
            "project_data":'{"settings":{}}',"prompt_optimizer":["b",0]}},
            "b":{"class_type":"MiniMaxH3PromptEnhancerT8","inputs":{}}}}
        self.assertIn("prompt_optimizer", adapt_prompt(graph)["prompt"]["a"]["inputs"])
