"""Exercise real child pipes; substitute Python for the two host executables."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"src/engine"))
import battle_engine as engine
import engine_host as hosts

CET = "Fatal error. Your Windows doesn't fully support CET. Please install all available Windows updates."
DEAD = f"import sys; print({CET!r}, file=sys.stderr); sys.exit(73)"
OK = """
import sys,json
for line in sys.stdin:
    item=json.loads(line)
    if 'templates' in item:
        print(json.dumps(dict(ready=True,templateCache=1,inspect=1)),flush=True)
    else:
        print('[{"outcomes":"W"}]',flush=True)
"""


class HostTests(unittest.TestCase):
    def setUp(self):
        engine.close_idle_worker()
        engine._preferred_host = None
        self.addCleanup(setattr,engine,'_preferred_host',None)
        folder = self.enterContext(tempfile.TemporaryDirectory(prefix='host 测试 '))
        root = Path(folder)
        self.pwsh = root/'pwsh.exe'
        self.dotnet = root/'dotnet.exe'
        for p in (self.pwsh,self.dotnet,self.pwsh.with_suffix('.dll')):
            p.touch()
        self.enterContext(patch.multiple(engine, HOME=root, PWSH=self.pwsh, WORKER=self.pwsh))
        self.enterContext(patch.object(engine.card_stats,"_ARCHIVE",self.pwsh))
        self.enterContext(patch.object(engine,"dependencies"))
        self.enterContext(patch.object(engine,"_counter_gaps",return_value={}))
        self.host = self.enterContext(patch.object(hosts,"system_dotnet",return_value=self.dotnet))
        self.addCleanup(engine.close_idle_worker)
        self.commands = []
        self.scripts = []
        self.notes = []
        start = engine._launch

        def launch(cmd):
            self.commands.append(cmd)
            return start([sys.executable,"-I","-B","-u","-c",self.scripts.pop(0)])

        self.enterContext(patch.object(engine,"_launch",side_effect=launch))

    def simulate(self, timeout=5):
        # Big enough to exercise a broken write as well as an EOF on read.
        with engine.worker({"templates":{"t":"x"*200000}},[],timeout=timeout,
                           diagnostics=self.notes.append) as send:
            self.assertTrue(send.inspect)
            return send({"pairs":[[0,0]]})[0]["outcomes"]

    def test_native_and_warm_worker(self):
        self.scripts=[OK]
        self.assertEqual([self.simulate(),self.simulate()],["W","W"])
        self.assertEqual(len(self.commands),1)
        self.assertEqual(self.commands[0][0],str(self.pwsh))
        self.host.assert_not_called()
        self.assertEqual(self.notes,[])

    def test_cet_retries_once_with_same_flags_and_original_dll(self):
        self.scripts=[DEAD,OK,OK]
        self.assertEqual(self.simulate(),"W")
        native,compat=self.commands
        self.assertEqual(compat,[str(self.dotnet),"exec",str(self.pwsh.with_suffix(".dll")),*native[1:]])
        self.assertIn("0x00000049",self.notes[0])
        self.assertIn(CET,self.notes[0])
        self.assertIn("dotnet exec",self.notes[-1])
        self.assertEqual(self.simulate(),"W")
        engine.close_idle_worker()
        self.assertEqual(self.simulate(),"W")
        self.assertEqual(self.commands,[native,compat,compat])

    def test_missing_dotnet_or_missing_dll(self):
        self.scripts=[DEAD,DEAD]
        self.host.return_value=None
        with self.assertRaisesRegex(ValueError,"CET.*dotnet"):
            self.simulate()
        self.host.return_value=self.dotnet
        self.pwsh.with_suffix('.dll').unlink()
        with self.assertRaisesRegex(ValueError,r"CET.*pwsh\.dll"):
            self.simulate()
        self.assertEqual(len(self.commands),2)

    def test_failed_second_host_and_bounded_diagnostics(self):
        self.scripts=[DEAD,"import sys; sys.stderr.write('Error: '+('x'*300000)+' end'); sys.exit(3)"]
        with self.assertRaisesRegex(ValueError,"兼容启动失败.*0x00000003") as error:
            self.simulate()
        self.assertEqual(len(self.commands),2)
        self.assertEqual(len(self.notes),2)
        self.assertIn("Error:",self.notes[1])
        self.assertTrue(self.notes[1].endswith(" end"))
        self.assertLess(len(self.notes[1]),2200)
        self.assertNotIn("Error:",str(error.exception))
        self.assertIsNone(engine._preferred_host)

    def test_unrelated_exit_even_with_same_exception_code(self):
        stop = ("import ctypes; ctypes.windll.kernel32.ExitProcess(ctypes.c_uint32(0x80131506))"
                if os.name=="nt" else "raise SystemExit(6)")
        self.scripts=["import sys; print('bad data',file=sys.stderr); "+stop]
        with self.assertRaisesRegex(ValueError,"意外退出") as error:
            self.simulate()
        if os.name=="nt":
            self.assertIn("0x80131506",str(error.exception))
        self.assertIn("bad data",self.notes[0])
        self.host.assert_not_called()

    def test_no_retry_after_handshake(self):
        self.scripts=["import sys; sys.stdin.readline(); print('{\"ready\":true,\"inspect\":1}',flush=True); "
                      "sys.stdin.readline(); "+DEAD]
        with self.assertRaises(hosts.HostFailure):
            self.simulate()
        self.assertEqual(len(self.notes),1)
        self.assertIn(CET,self.notes[0])
        self.host.assert_not_called()

    def test_timeout_does_not_trigger_compat(self):
        self.scripts=["import time; time.sleep(10)"]
        with self.assertRaisesRegex(ValueError,"超时"):
            self.simulate(timeout=.2)
        self.host.assert_not_called()

    def test_malformed_json_is_not_a_cet_failure(self):
        self.scripts=["import sys; sys.stdin.readline(); print('invalid', flush=True)"]
        with self.assertRaisesRegex(ValueError,"格式无效"):
            self.simulate()
        self.host.assert_not_called()


@unittest.skipUnless(os.name == 'nt', 'Windows registry lookup')
class DotnetDiscoveryTests(unittest.TestCase):
    def test_machine_x64_and_program_files(self):
        import winreg
        with tempfile.TemporaryDirectory(prefix="dotnet 客户端 ") as tmp:
            parent = Path(tmp)
            binary = parent/"dotnet/dotnet.exe"
            binary.parent.mkdir()
            binary.touch()
            with patch.object(winreg,"OpenKey",return_value=MagicMock()), \
                    patch.object(winreg,"QueryValueEx",return_value=(str(binary.parent),winreg.REG_SZ)) as read:
                self.assertEqual(hosts.system_dotnet(),binary)
                self.assertEqual(read.call_args.args[1],"InstallLocation")
                read.side_effect = [FileNotFoundError(), FileNotFoundError(), (str(parent),winreg.REG_SZ)]
                self.assertEqual(hosts.system_dotnet(),binary)
                self.assertEqual(read.call_args.args[1],"ProgramFilesDir")

    def test_never_search_cwd_or_path(self):
        import winreg
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/"dotnet.exe").touch()
            with patch.dict(os.environ,PATH=tmp), patch.object(winreg,"OpenKey",side_effect=OSError()):
                self.assertIsNone(hosts.system_dotnet())


if __name__=="__main__":
    unittest.main()
