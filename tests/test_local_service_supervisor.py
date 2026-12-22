from unittest.mock import Mock

from app.core.local_service_supervisor import ManagedService, local_environment


def test_supervisor_restarts_exited_service_without_duplicate(tmp_path):
    child = Mock()
    child.poll.return_value = None
    spawn = Mock(return_value=child)
    service = ManagedService('test', ['python', 'test.py'], 'http://127.0.0.1:1/health',
                             tmp_path, probe=lambda _: False, spawn=spawn)
    service.check(now=0)
    service.check(now=30)
    assert spawn.call_count == 1
    child.poll.return_value = 1
    service.check(now=60)
    assert spawn.call_count == 2


def test_supervisor_does_not_start_healthy_existing_service(tmp_path):
    spawn = Mock()
    service = ManagedService('test', ['python'], 'http://127.0.0.1:1/health', tmp_path,
                             probe=lambda _: True, spawn=spawn)
    service.check(now=0)
    spawn.assert_not_called()


def test_local_environment_removes_remote_credentials():
    env = local_environment({'OPENAI_API_KEY': 'private', 'GOOGLE_API_KEY': 'private',
                             'LLM_PROVIDER': 'openai', 'AGENT_MODEL': 'remote', 'PATH': 'keep',
                             'CUDA_VISIBLE_DEVICES': '-1'})
    assert env['LLM_PROVIDER'] == 'ollama'
    assert env['AGENT_MODEL'] == env['OLLAMA_MODEL'] == 'mistral:latest'
    assert env['OPENAI_API_KEY'] == env['GOOGLE_API_KEY'] == ''
    assert env['TTS_PROVIDER'] == 'local'
    assert env['PATH'] == 'keep'
    assert 'CUDA_VISIBLE_DEVICES' not in env
