"""Run an approved Autoloop role through Google's local Antigravity CLI."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from uuid import NAMESPACE_URL, uuid5

from . import goal_checks
from .goal_app_server import GoalAppServerError, _Connection, _result_matches, _supervise, _uuid
from .outer_verification import capture
from .team_profiles import GOOGLE_MODEL_REGISTRY


_SETTINGS = {
    'agentMode': '',
    'toolPermission': 'strict',
    'allowNonWorkspaceAccess': False,
    'disableSlashCommands': True,
    'useG1Credits': False,
    'trustedWorkspaces': [],
    'permissions': {'allow': [], 'ask': [], 'deny': [
        f'{tool}(*)' for tool in ('command', 'unsandboxed', 'read_file', 'write_file', 'read_url',
                                 'execute_url', 'mcp')
    ]},
}
_MAX_CONTEXT_BYTES = 180_000
_SANDBOX = Path('/usr/bin/sandbox-exec')
_model_cache = {}
_model_lock = threading.Lock()
_ARTIFACT_CHANGE = {
    'type': 'object',
    'properties': {
        'path': {'type': 'string'},
        'action': {'type': 'string', 'enum': ['write', 'delete']},
        'content': {'type': 'string'},
    },
    'required': ['path', 'action', 'content'],
    'additionalProperties': False,
}
SANDBOX_VERIFIERS = ('json_parse', 'python_syntax', 'python_unittest', 'node_syntax', 'node_test')
MAX_SANDBOX_CHECKS = 6
_SANDBOX_CHECK_TIMEOUT = 10
_SANDBOX_OUTPUT_BYTES = 2000
_SANDBOX_CAPTURE_BYTES = 64 * 1024
_VERIFY_REQUEST = {
    'type': 'object',
    'properties': {
        'kind': {'type': 'string', 'enum': list(SANDBOX_VERIFIERS)},
        'target': {'type': 'string'},
    },
    'required': ['kind', 'target'],
    'additionalProperties': False,
}


def _owner_home():
    import pwd

    # The Codex worker has a separate HOME. Google authentication belongs to
    # the macOS login account and stays in the official CLI's keychain path.
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def executable():
    if sys.platform != 'darwin' or not _SANDBOX.is_file():
        return None
    override = os.environ.get('AUTOLOOP_ANTIGRAVITY_EXECUTABLE')
    path = Path(override) if override else _owner_home() / '.local/share/autoloop/antigravity/agy'
    if not path.is_absolute():
        return None
    try:
        if not path.is_file() or not os.access(path, os.X_OK):
            return None
        info = path.stat()
    except OSError:
        return None
    if info.st_uid != os.getuid() or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return None
    return path.resolve()


def _seatbelt(program, staging, private_directories):
    home = _owner_home()
    # The provider keeps its own login. Personal rules, hooks, local apps and
    # workspace files must not reach the CLI's independent agent session.
    discovery = [home / '.gemini' / name for name in (
        'agents', 'extensions', 'skills', 'AGENTS.md', 'GEMINI.md', 'settings.json',
    )] + [home / name for name in ('.agents', 'AGENTS.md', 'GEMINI.md')]
    discovery += [home / '.gemini/config' / name for name in (
        'agents', 'plugins', 'skills', 'hooks.json', 'mcp_config.json', 'rules', 'sidecars',
    )]
    discovery += [home / '.gemini/antigravity-cli' / name for name in (
        'settings.json', 'hooks.json', 'mcp_config.json', 'plugins', 'skills', 'rules', 'agents',
    )]
    discovery += [home / name for name in (
        'Documents', 'Desktop', 'Downloads', '.codex', '.ssh', '.aws', '.agent-autoloop',
        'Library/Application Support/Autoloop',
    )]
    return '\n'.join([
        '(version 1)', '(allow default)',
        '(deny process-exec)',
        f'(allow process-exec (literal {json.dumps(str(program))}) (literal "/usr/bin/security"))',
        *[f'(deny file-read* file-write* (subpath {json.dumps(str(path), ensure_ascii=False)}))'
          for path in discovery],
        *[f'(deny file-read* file-write* (subpath {json.dumps(str(path), ensure_ascii=False)}))'
          for path in private_directories],
        f'(deny file-write* (literal {json.dumps(str(program))}))',
        f'(allow file-read* file-write* (subpath {json.dumps(str(staging), ensure_ascii=False)}))',
    ])


def _model_aliases(output):
    ids = {line.split('\t', 1)[0] for line in output.splitlines() if '\t' in line}
    result = {}
    for model, (_, efforts) in GOOGLE_MODEL_REGISTRY.items():
        for effort in efforts:
            aliases = (f'{model}-thinking', model) if effort == 'auto' else (f'{model}-{effort}',)
            slug = next((alias for alias in aliases if alias in ids), None)
            if slug:
                result.setdefault(model, {})[effort] = slug
    return result


def _environment(staging):
    return {'PATH': '/usr/bin:/bin', 'HOME': str(_owner_home()), 'TMPDIR': str(staging), 'LANG': 'en_US.UTF-8'}


def available_models():
    program = executable()
    if program is None:
        return {}
    with _model_lock:
        expires, models = _model_cache.get(program, (0, {}))
        if time.monotonic() < expires:
            return models
        with tempfile.TemporaryDirectory(prefix='autoloop-google-models-') as temporary:
            staging = Path(temporary).resolve()
            policy = staging / 'list.sb'
            try:
                policy.write_text(_seatbelt(program, staging, ()))
                listing = subprocess.run(
                    [str(_SANDBOX), '-f', str(policy), str(program), '--log-file', str(staging / 'cli.log'), 'models'],
                    env=_environment(staging), cwd=staging, stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, timeout=8, check=True,
                )
                from .drivers.agy_driver import parse_agy_models_output
                models = parse_agy_models_output(listing.stdout)['efforts'] or _model_aliases(listing.stdout)
            except (OSError, subprocess.SubprocessError):
                models = {}
        _model_cache[program] = (time.monotonic() + (60 if models else 8), models)
        return models


def _inputs(workspace):
    fingerprint, files, occupied = capture(workspace)
    contents = {}
    for name, data in files.items():
        if any(part.startswith('.') for part in name.split('/')):
            continue
        try:
            contents[name] = data.decode('utf-8')
        except UnicodeDecodeError:
            continue
    return fingerprint, contents, occupied


def _apply(workspace, before, occupied, provided, changes):
    if (type(changes) is not list or len(changes) > goal_checks.MAX_ENTRIES
            or capture(workspace)[0] != before):
        raise ValueError('candidate changed or too many proposed edits')
    staged = {}
    aliases = {goal_checks._fold(path): (path, directory) for path, directory in occupied.items()}
    for item in changes:
        path = goal_checks._path(item['path'])
        parts = path.split('/')
        parents = ['/'.join(parts[:index]) for index in range(1,len(parts))]
        if (goal_checks._fold(Path(path).name) == 'agents.md'
                or aliases.get(goal_checks._fold(path), (path, False)) != (path, False)
                or any(aliases.get(goal_checks._fold(parent), (parent, True)) != (parent, True)
                       for parent in parents)
                or any(goal_checks._overlap(other, path) for other in staged)
                or (path in occupied and path not in provided)
                or item['action'] not in ('write', 'delete')):
            raise ValueError('artifact path conflicts with the candidate')
        content = item['content'].encode('utf-8')
        if item['action'] == 'delete':
            if content or path not in before['files']:
                raise ValueError('cannot delete an unregistered artifact')
            staged[path] = None
            continue
        if len(content) > goal_checks.MAX_WORKSPACE_FILE or '\x00' in item['content']:
            raise ValueError('artifact exceeds the text file limit')
        staged[path] = content
    for path, content in staged.items():
        target = workspace / path
        if content is None:
            target.unlink()
            continue
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='wb', dir=target.parent, delete=False) as f:
            temporary = Path(f.name)
            f.write(content)
        try:
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def _verify_seatbelt(workspace, executable, runtime=()):
    roots = (workspace, '/System', '/usr/lib', '/usr/share/zoneinfo', *runtime)
    readable = ' '.join(f'(subpath {json.dumps(str(path))})' for path in roots)
    program = f'(literal {json.dumps(str(executable))})'
    return '\n'.join([
        '(version 1)',
        '(deny default)',
        '(deny network*)',
        '(deny file-write*)',
        f'(allow process-exec {program})',
        '(allow file-read-metadata)',
        f'(allow file-read-data {readable} {program} (literal "/") (literal "/dev/null") (literal "/dev/urandom"))',
        f'(allow file-map-executable {readable} {program})',
        '(allow sysctl-read)',
    ])


def _truncate_output(raw):
    text = raw if isinstance(raw, str) else raw.decode('utf-8', errors='replace')
    encoded = text.encode('utf-8')
    if len(encoded) <= _SANDBOX_OUTPUT_BYTES:
        return text
    return encoded[:_SANDBOX_OUTPUT_BYTES].decode('utf-8', errors='ignore') + '…'


def _verify_requests(requests):
    if type(requests) is not list or len(requests) > MAX_SANDBOX_CHECKS:
        raise ValueError('沙箱验证请求超出数量上限或格式无效')
    validated = []
    for item in requests:
        if type(item) is not dict or set(item) != {'kind', 'target'}:
            raise ValueError('沙箱验证项格式无效')
        kind = item['kind']
        if kind not in SANDBOX_VERIFIERS:
            raise ValueError('不允许的沙箱验证类型')
        target = goal_checks._path(item['target'])
        if ((kind.startswith('python_') and not target.endswith('.py'))
                or (kind.startswith('node_') and not target.endswith(('.js', '.mjs', '.cjs')))):
            raise ValueError('沙箱验证目标与验证类型的文件扩展名不匹配')
        validated.append((kind, target))
    return validated


def _run_verification(command, staging, deadline):
    output = {'stdout': bytearray(), 'stderr': bytearray()}
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(staging), 'TMPDIR': str(staging), 'LANG': 'en_US.UTF-8'}
    with subprocess.Popen(command, cwd=staging, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as process:
        try:
            with selectors.DefaultSelector() as selector:
                for key in output:
                    selector.register(getattr(process, key), selectors.EVENT_READ, key)
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    for stream, _ in selector.select(remaining):
                        chunk = os.read(stream.fd, 8192)
                        if not chunk:
                            selector.unregister(stream.fileobj)
                            continue
                        output[stream.data].extend(chunk)
                        if len(output[stream.data]) > _SANDBOX_CAPTURE_BYTES:
                            raise ValueError('沙箱验证输出超出上限')
            status = process.wait(timeout=max(0, deadline - time.monotonic()))
            return status, _truncate_output(output['stdout']), _truncate_output(output['stderr'])
        finally:
            if process.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)


def _verification_node():
    # launchd 使用精简 PATH，同一份源码也要识别常见的本机 Node 安装。
    for candidate in (shutil.which('node'), '/opt/homebrew/bin/node', '/usr/local/bin/node',
                      _owner_home() / '.local/node/bin/node'):
        if not candidate or not Path(candidate).is_absolute():
            continue
        try:
            program = Path(candidate).resolve(strict=True)
            info = program.stat()
        except OSError:
            continue
        if (stat.S_ISREG(info.st_mode) and info.st_uid in (0, os.getuid())
                and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH) and os.access(program, os.X_OK)):
            return program
    raise ValueError('本机未找到可用于沙箱验证的 Node 解释器')


def _verification_command(kind, target, staging):
    if kind == 'python_unittest':
        # -I/-S keeps the account's Python packages and startup hooks out of the verifier.
        prefix = Path(sys.base_prefix).resolve(strict=True)
        framework = prefix / 'Resources/Python.app/Contents/MacOS/Python'
        program = (framework if framework.is_file() else Path(sys.executable)).resolve(strict=True)
        runtime = (prefix,) if framework.is_file() else (prefix / 'lib',)
        bootstrap = ('import os, sys, unittest; sys.path.insert(0, os.getcwd()); '
                     'unittest.main(module=None)')
        args = ['-I', '-S', '-B', '-c', bootstrap, target]
    else:
        program = _verification_node()
        runtime = ()
        args = (['--check', target] if kind == 'node_syntax'
                else ['--test', '--experimental-test-isolation=none', target])
    return [str(_SANDBOX), '-p', _verify_seatbelt(staging, program, runtime), str(program), *args]


def _run_sandboxed_snapshot(files, requests, *, deadline, use_seatbelt):
    from superagent.goal_team_run import materialize

    receipts = []
    for kind, target in requests:
        started = time.monotonic()
        if started >= deadline:
            exit_code, stdout, stderr = 124, '', '本轮剩余时间不足以自测'
        elif target not in files:
            exit_code, stdout, stderr = -1, '', '自测目标必须是候选中的普通文件，并且大小须在快照上限内'
        elif kind in ('json_parse', 'python_syntax'):
            try:
                if kind == 'json_parse':
                    goal_checks._strict_output(files[target])
                else:
                    compile(files[target].decode('utf-8'), target, 'exec')
                exit_code, stdout, stderr = 0, 'JSON 解析通过' if kind == 'json_parse' else 'Python 语法检查通过', ''
            except (UnicodeError, SyntaxError, ValueError, OverflowError, RecursionError):
                exit_code, stdout, stderr = 1, '', '候选文件无法通过格式或语法检查'
        elif not use_seatbelt or sys.platform != 'darwin' or not _SANDBOX.is_file():
            exit_code, stdout, stderr = -1, '', '本机 Seatbelt 不可用，未启动自测命令'
        else:
            try:
                with tempfile.TemporaryDirectory(prefix='autoloop-ag-verify-', dir='/private/tmp') as temp:
                    staging = Path(temp) / 'candidate'
                    materialize(files, staging)
                    command = _verification_command(kind, target, staging)
                    exit_code, stdout, stderr = _run_verification(command, staging, deadline)
            except (TimeoutError, subprocess.TimeoutExpired):
                exit_code, stdout, stderr = 124, '', '沙箱验证超时'
            except (OSError, ValueError):
                exit_code, stdout, stderr = -1, '', '无法完成沙箱验证或验证输出超出上限'
        duration_ms = int((time.monotonic() - started) * 1000)
        receipts.append({
            'name': 'antigravity_sandbox_verify',
            'kind': kind,
            'target': target,
            'settled': True,
            'paired': True,
            'status': 'completed' if exit_code == 0 else 'failed',
            'exit_code': exit_code,
            'stdout': stdout,
            'stderr': stderr,
            'duration_ms': duration_ms,
        })
    return receipts


def _verification_snapshot(workspace):
    checkpoint, files, _ = capture(Path(workspace).absolute())
    return checkpoint, {
        name: data for name, data in files.items() if not any(part.startswith('.') for part in name.split('/'))
    }


def run_sandboxed_verifications(workspace, requests, *, timeout=_SANDBOX_CHECK_TIMEOUT, use_seatbelt=True):
    """从有界快照运行一批白名单自测，执行类检查须在可用的 Seatbelt 内运行。"""
    safe_requests = _verify_requests(requests)
    deadline = time.monotonic() + min(_SANDBOX_CHECK_TIMEOUT, timeout)
    _, files = _verification_snapshot(workspace)
    return _run_sandboxed_snapshot(files, safe_requests, deadline=deadline, use_seatbelt=use_seatbelt)


def _response_schema(schema, writable, *, allow_sandbox_verify=False):
    if not writable and not allow_sandbox_verify:
        return schema
    props = {'result': schema}
    required = ['result']
    if writable:
        props['changes'] = {'type': 'array', 'items': _ARTIFACT_CHANGE}
        required.append('changes')
    if allow_sandbox_verify:
        props['verify_requests'] = {'type': 'array', 'items': _VERIFY_REQUEST, 'maxItems': MAX_SANDBOX_CHECKS}
        required.append('verify_requests')
    return {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': False}


def _get_event(connection, deadline):
    return connection.read_event(deadline, lambda event: event.get('event') in ('init', 'step_update', 'result'))


def _exchange(connection, *, staging, model, schema, packet, deadline, launch_gate, evidence,
              cli_model=None):
    init = _get_event(connection, deadline)
    if init['event'] == 'result' and 'authentication' in init.get('result', {}).get('error', '').lower():
        raise GoalAppServerError('auth_required', '请在本机 Google Antigravity 中确认登录后重试')
    config = init.get('init') or {}
    if (init['event'] != 'init' or config.get('cwd') != str(staging) or config.get('model') != (cli_model or model)
            or config.get('permission_mode') != 'strict' or config.get('json_schema') != schema):
        raise GoalAppServerError('config_mismatch', 'Antigravity did not apply the approved role settings')
    session = _uuid(init.get('conversation_id'))
    evidence.update(session=session, model=model, approval_policy='strict')
    connection.send(packet, deadline, gate=launch_gate)
    # EOF completes the single-turn streaming session.
    connection.process.stdin.close()
    while True:
        event = _get_event(connection, deadline)
        if event['event'] == 'step_update':
            step = event.get('step_update') or {}
            if (step.get('conversation_id') != session
                    or step.get('step_type') not in ('user_input', 'agent_response', 'checkpoint', 'finish')
                    or step.get('tool_info') or step.get('subagent_info')):
                raise GoalAppServerError('unexpected_request', 'Antigravity requested a tool outside the role')
            continue
        result = event.get('result') or {}
        reply = result.get('structured_output')
        if event['event'] != 'result' or result.get('conversation_id') != session:
            raise GoalAppServerError('invalid_protocol', 'Antigravity returned an unrelated role result')
        if result.get('status') != 'SUCCESS' or not _result_matches(reply, schema):
            raise GoalAppServerError('invalid_output', 'Antigravity returned an unsuccessful or invalid role result')
        counts = result.get('usage') or {}
        usage = {key: counts[source] for key, source in {
            'input_tokens': 'input_tokens', 'output_tokens': 'output_tokens',
            'cached_input_tokens': 'cache_read_tokens', 'reasoning_output_tokens': 'thinking_tokens',
            'total_tokens': 'total_tokens',
        }.items() if type(counts.get(source)) is int and counts[source] >= 0}
        # The CLI only exposes a conversation ID. Derive the local one-turn
        # receipt ID from that conversation, without claiming a provider turn ID.
        evidence.update(turn=str(uuid5(NAMESPACE_URL, f'antigravity:{session}:1')),
                        usage=usage or None, usage_source='antigravity' if usage else None)
        return reply


def invoke(*, model, effort, sandbox, prompt, schema, workspace, output_dir, deadline,
           launch_gate=contextlib.nullcontext, read_challenge=None, sandbox_verify=False):
    program = executable()
    if program is None:
        raise GoalAppServerError('provider_unavailable', '本机的 Google Antigravity CLI 暂不可用')
    writable = sandbox == 'workspace-write'
    allow_verify = bool(sandbox_verify)
    evidence = dict(requested_model=model, effort=effort, sandbox=sandbox, started_ns=time.time_ns(),
                    usage=None, tools=[], sandbox_verify_enabled=allow_verify)
    try:
        model_flags = ['--model', model, '--effort', effort]
        cli_model = None
        if effort == 'auto':
            cli_model = available_models().get(model, {}).get(effort)
            if cli_model is None:
                raise GoalAppServerError('provider_unavailable', '当前 Antigravity 账号无法使用本单选定的模型')
            model_flags = ['--model', cli_model]
        workspace = Path(workspace).resolve(strict=True)
        checkpoint, files, occupied = _inputs(workspace)
        response_schema = _response_schema(schema, writable, allow_sandbox_verify=allow_verify)
        verify_hint = (
            '可在 verify_requests 中提交最多 6 项只读隔离沙箱自测（kind 仅限 json_parse/python_syntax/'
            'python_unittest/node_syntax/node_test，target 为相对文件路径），由宿主在应用变更后执行并记入回执。'
            if allow_verify else '先仔细自查，不得声称运行了 shell 或工作台验收。'
        )
        delivery = ('只通过 changes 提交文件变更。write 的 content 写完整文本，delete 的 content 留空。'
                    + verify_hint if writable else
                    ('本角色只读，直接返回要求的回执。' + (verify_hint if allow_verify else '')))
        input_text = (f'{prompt}\n你只能处理下方工单候选文本。系统会核对路径并应用变更。'
                      f'不要调用任何工具。{delivery}\n候选文本文件：\n'
                      + json.dumps(files, ensure_ascii=False))
        packet = (json.dumps({'event': 'user', 'message': {'content': input_text}}, ensure_ascii=False)+'\n').encode()
        if len(packet) > _MAX_CONTEXT_BYTES:
            raise GoalAppServerError('input_budget', 'Antigravity 可处理的本轮候选文本超出大小上限')
        with tempfile.TemporaryDirectory(prefix='autoloop-antigravity-') as temporary:
            staging = Path(temporary).resolve()
            settings = staging / 'settings.json'
            settings.write_text(json.dumps(_SETTINGS))
            schema_path = staging / 'response.json'
            schema_path.write_text(json.dumps(response_schema))
            policy = staging / 'role.sb'
            private_directory = Path(output_dir).resolve().parent
            policy.write_text(_seatbelt(program, staging, (workspace, private_directory)))
            remaining = int(deadline-time.monotonic())
            if remaining <= 0:
                raise GoalAppServerError('timeout', 'Antigravity 的角色调用已超过时限')
            command = [
                str(_SANDBOX), '-f', str(policy), str(program), '--settings', str(settings),
                '--sandbox', '--disable-slash-commands', *model_flags,
                '--print=', '--input-format', 'stream-json', '--output-format', 'stream-json',
                '--json-schema', str(schema_path), '--print-timeout', f'{remaining}s',
                '--log-file', str(staging / 'cli.log'),
            ]
            env = _environment(staging)
            # Process receipts remain in the existing recovery directory. Publication is atomic on the same volume.
            with tempfile.TemporaryDirectory(prefix='role-antigravity-', dir=output_dir) as record:
                with _supervise(command, output_dir, Path(record), env, cwd=staging) as (process, check, sample):
                    with selectors.DefaultSelector() as streams:
                        reply = _exchange(_Connection(process, streams, check, sample), staging=staging, model=model,
                                          schema=response_schema, packet=packet, deadline=deadline,
                                          launch_gate=launch_gate, evidence=evidence, cli_model=cli_model)
        verify_requests = _verify_requests(reply['verify_requests']) if allow_verify else []
        with launch_gate():
            if writable:
                _apply(workspace, checkpoint, occupied, files, reply['changes'])
                result = reply['result']
            else:
                result = reply['result'] if allow_verify else reply
                if read_challenge:
                    evidence['tools'].append({
                        'name':'antigravity_context', 'settled':True, 'paired':True, 'status':'completed', 'exit_code':0,
                        'candidate_reads': [
                            {'path':path,'sha256':hashlib.sha256(text.encode()).hexdigest()}
                            for path, text in files.items()
                        ],
                    })
            if verify_requests:
                verification_checkpoint, verification_files = _verification_snapshot(workspace)
                if not writable and verification_checkpoint != checkpoint:
                    raise ValueError('本轮候选已经变化，无法绑定自测结果')
        if verify_requests:
            # 自测不占用工作台写事务，暂停和工单修改可以继续生效。
            verifications = _run_sandboxed_snapshot(
                verification_files, verify_requests,
                deadline=min(deadline, time.monotonic() + _SANDBOX_CHECK_TIMEOUT), use_seatbelt=True,
            )
            with launch_gate():
                evidence['tools'].extend(verifications)
                evidence['sandbox_verifications'] = verifications
    except GoalAppServerError as error:
        error.evidence.update(evidence, ended_ns=time.time_ns(), failure_code=error.code)
        raise
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
        raise GoalAppServerError(
            'process_error', '无法启动 Antigravity 或应用本轮候选修改',
            evidence=dict(evidence, ended_ns=time.time_ns()),
        ) from None
    return dict(evidence, result=result, ended_ns=time.time_ns())
