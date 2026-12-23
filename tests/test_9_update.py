"""在线更新：检查版本、下载、校验（模拟 GitHub）。安装替换在本机打包后实测。"""
import os
import sys
import time
import unittest

from tests.helpers import fresh_data_dir
from tests.mock_github import MockGitHub

from app import updater  # noqa: E402


class TestUpdate(unittest.TestCase):
    def setUp(self):
        fresh_data_dir()
        self.asset = updater.ASSETS.get(sys.platform, "xiecailiao-mac.zip")
        self.gh = MockGitHub(tag="v9.9.0", files={self.asset: b"PK-fake-zip" * 1000}).start()
        updater.API = self.gh.url
        updater.ASSETS[sys.platform] = self.asset
        updater.state.update(phase="idle", done=0, total=0, message="", release=None, file="")

    def tearDown(self):
        self.gh.stop()

    def wait(self):
        for _ in range(100):
            if updater.status()["phase"] != "downloading":
                break
            time.sleep(0.05)
        return updater.status()

    def test_check_download_verify(self):
        self.assertGreater(updater.parse_version("v1.10.0"), updater.parse_version("1.9.9"))
        d = updater.check()
        self.assertTrue(d["ok"] and d["has_update"], d)
        self.assertEqual(d["latest"], "v9.9.0")
        updater.start_download()
        s = self.wait()
        self.assertEqual(s["phase"], "ready", s)
        with open(s["file"], "rb") as f:
            self.assertEqual(f.read(), b"PK-fake-zip" * 1000)
        # 源码运行不能自动替换
        with self.assertRaises(ValueError):
            updater.apply()

    def test_bad_checksum_and_no_release(self):
        self.gh.sums[self.asset] = "0" * 64
        updater.check()
        updater.start_download()
        s = self.wait()
        self.assertEqual(s["phase"], "error")
        self.assertIn("校验不一致", s["message"])
        self.assertFalse(os.path.exists(os.path.join(updater.work_dir(), self.asset)))
        self.gh.tag = ""
        d = updater.check()
        self.assertFalse(d["ok"])
        self.assertIn("还没有发布", d["message"])

    def test_forced_mark(self):
        self.assertFalse(updater.check()["forced"])
        self.gh.notes = "修复重要问题\n[必须更新]"
        d = updater.check()
        self.assertTrue(d["forced"])
        self.assertEqual(d["release"]["notes"], "修复重要问题")            # 标记不显示给用户
        # 最新版没标，但漏掉的中间版本标了 → 也算必须更新；比当前还旧的不算
        self.gh.notes = "普通更新"
        self.gh.history = [("v9.8.0", "[必须更新]"), ("v0.1.0", "x")]
        self.assertTrue(updater.check()["forced"])
        self.gh.history = [("v0.1.0", "[必须更新]")]
        self.assertFalse(updater.check()["forced"])
        # 已是最新版时不会强制
        self.gh.tag, self.gh.notes = "v0.0.1", "[必须更新]"
        d = updater.check()
        self.assertFalse(d["has_update"] or d["forced"])

    def test_token_not_sent_to_storage(self):
        os.environ["XCL_GITHUB_TOKEN"] = "t-123"
        try:
            updater.check()
            updater.start_download()
            self.wait()
        finally:
            del os.environ["XCL_GITHUB_TOKEN"]
        auth = {r["path"].split("/")[1]: r["auth"] for r in self.gh.requests}
        self.assertEqual(auth["repos"], "Bearer t-123")
        self.assertEqual(auth["storage"], "")      # 跳转到存储服务器后不带令牌


if __name__ == "__main__":
    unittest.main()
