import importlib.util, os, signal, subprocess, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, call
spec=importlib.util.spec_from_file_location('engine_shutdown',Path(__file__).resolve().parents[1]/'Resources/engine.py')
e=importlib.util.module_from_spec(spec); spec.loader.exec_module(e)
APP='/Applications/WhatsApp.app/Contents/MacOS/WhatsApp'
HELPER='/Applications/WhatsApp.app/Contents/Frameworks/WhatsApp Helper.app/Contents/MacOS/WhatsApp Helper'
class ShutdownTests(unittest.TestCase):
    def test_scoped_process_scan(self):
        u=os.geteuid()
        ps=f' 11 {u} {APP}\n 12 {u} {HELPER}\n 13 {u} /Applications/Other.app/Contents/MacOS/WhatsAppish\n 14 {u+1} {APP}\n'
        with patch.object(e.subprocess,'run',side_effect=[subprocess.CompletedProcess([],0,ps,''),subprocess.CompletedProcess([],0,'11\n','')]):
            self.assertEqual(e.whatsapp_processes(),{11:APP,12:HELPER})
    def test_unknown_main_blocks_writes_and_signals(self):
        with patch.object(e.subprocess,'run',side_effect=[subprocess.CompletedProcess([],0,'',''),subprocess.CompletedProcess([],0,'31\n','')]), patch.object(e,'verified_executable',return_value=None):
            self.assertEqual(e.whatsapp_processes(),{31:None})
        with patch.object(e,'whatsapp_processes',return_value={31:None}),patch.object(e.os,'kill') as kill:
            with self.assertRaises(RuntimeError): e.quit_check()
            with self.assertRaises(RuntimeError): e.signal_whatsapp(signal.SIGKILL)
            kill.assert_not_called()
    def test_scan_failure(self):
        with patch.object(e.subprocess,'run',return_value=subprocess.CompletedProcess([],2,'','error')):
            with self.assertRaises(RuntimeError): e.whatsapp_processes()
    def test_pgrep_failure(self):
        with patch.object(e.subprocess,'run',side_effect=[subprocess.CompletedProcess([],0,'',''),subprocess.CompletedProcess([],2,'','error')]):
            with self.assertRaises(RuntimeError): e.whatsapp_processes()
    def test_graceful_exit(self):
        with patch.object(e,'wait_for_exit',return_value=True),patch.object(e,'signal_whatsapp') as send:
            self.assertEqual(e.shutdown_whatsapp(),'graceful'); send.assert_not_called()
    def test_term_exit(self):
        with patch.object(e,'wait_for_exit',side_effect=[False,True]),patch.object(e,'signal_whatsapp') as send:
            self.assertEqual(e.shutdown_whatsapp(),'terminated'); send.assert_called_once_with(signal.SIGTERM)
    def test_force_kill_exit(self):
        with patch.object(e,'wait_for_exit',side_effect=[False,False,True]),patch.object(e,'signal_whatsapp') as send:
            self.assertEqual(e.shutdown_whatsapp(),'force-killed'); self.assertEqual(send.call_args_list,[call(signal.SIGTERM),call(signal.SIGKILL)])
    def test_persistent_process_stops_pipeline(self):
        with patch.object(e,'wait_for_exit',return_value=False),patch.object(e,'signal_whatsapp'):
            with self.assertRaises(RuntimeError): e.shutdown_whatsapp()
    def test_signal_rechecks_identity(self):
        with patch.object(e,'whatsapp_processes',side_effect=[{11:APP,12:HELPER},{11:APP},{12:APP}]),patch.object(e.os,'kill') as kill:
            self.assertEqual(e.signal_whatsapp(signal.SIGKILL),[11]); kill.assert_called_once_with(11,signal.SIGKILL)
    def test_process_reappears_during_quiet_window(self):
        with patch.object(e,'whatsapp_processes',side_effect=[{}, {11:APP}, {}, {}, {}]),patch.object(e.time,'monotonic',side_effect=[0,0,.25,.5,.75,1.0]),patch.object(e.time,'sleep'):
            self.assertTrue(e.wait_for_exit(2))
    def test_exclusive_operation(self):
        with tempfile.TemporaryDirectory() as d,patch.object(e,'APP',Path(d)):
            with e.exclusive_operation():
                with self.assertRaises(RuntimeError):
                    with e.exclusive_operation(): pass
            with e.exclusive_operation(): pass
