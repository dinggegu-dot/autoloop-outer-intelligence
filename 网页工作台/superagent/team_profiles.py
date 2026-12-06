"""由安装包登记角色档案。工单冻结已批准的版本，正文不能指定模型或可执行程序。"""
from __future__ import annotations

from copy import deepcopy


LEGACY_TEAM = {
    'version': 1, 'runtime': 'codex-app-server',
    'roles': {'lead': 'gpt-6.2-sol', 'advisor': 'gpt-6.2-sol', 'design_advisor': 'gpt-6.2-astra',
              'implementer': 'gpt-6.2-sol', 'reviewer': 'gpt-6.2-sol'},
    'max_roles_per_assignment': 5, 'max_roles_per_ticket': 30,
}
ROUTER_TEAM = {
    **LEGACY_TEAM, 'version': 2,
    'roles': {**LEGACY_TEAM['roles'], 'advisor': 'gpt-6.2-astra'},
    'efforts': {'lead': 'medium', 'advisor': 'high', 'design_advisor': 'high',
                'implementer': 'medium', 'reviewer': 'high'},
    'comparison_lead_effort': 'high',
}
PROFILES = {1: LEGACY_TEAM, 2: ROUTER_TEAM}
CURRENT_VERSION = 2
SELECTED_VERSION = 3
MIXED_VERSION = 4
CATALOGUE_VERSION = 5
SANDBOX_VERIFICATION_VERSION = 6
UNIFIED_CLI_PARITY_VERSION = 7
CODEX = 'codex-app-server'
ANTIGRAVITY = 'antigravity-cli'
DETERMINISTIC = 'deterministic'
ANTIGRAVITY_SANDBOX_VERIFY_ROLES = frozenset(('lead', 'implementer', 'reviewer'))
OUTER_ROLE_LABELS = {
    'intake': '接单与决策板',
    'acceptance': '验收契约设计',
    'coordinator': '跨阶段协调',
}
OUTER_ROLE_DESCRIPTIONS = {
    'intake': '理解用户原话、查重归属并压缩确认决策板',
    'acceptance': '将目标转成可独立机验的验收契约与缺口清单',
    'coordinator': '验收失败时读宿主取证快照，决定局部返修或重规划',
}
ROLE_LABELS = {'lead': '负责人', 'advisor': '只读顾问', 'design_advisor': '复杂设计顾问',
               'implementer': '执行者', 'reviewer': '复核者'}
ROLE_DESCRIPTIONS = {
    'lead': '拆解方案、比选方向与复验候选',
    'advisor': '独立提出方案并审阅封存初稿',
    'design_advisor': '遇到高难架构取舍时独立把关',
    'implementer': '按清单修改文件并自测',
    'reviewer': '按已批准条款独立核验成品',
}
STEWARD_ROLE_LABELS = {'steward': '复盘管家'}
STEWARD_ROLE_DESCRIPTIONS = {'steward': '异步汇总退回批注与 30 天战绩，提出路由与规则建议'}
ALL_ROLE_LABELS = {**OUTER_ROLE_LABELS, **ROLE_LABELS, **STEWARD_ROLE_LABELS}
ALL_ROLE_DESCRIPTIONS = {**OUTER_ROLE_DESCRIPTIONS, **ROLE_DESCRIPTIONS, **STEWARD_ROLE_DESCRIPTIONS}
DEFAULT_OUTER_ROLES = {
    'intake': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'low'},
    'acceptance': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'medium'},
    'coordinator': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'high'},
}
DEFAULT_STEWARD_ROLE = {'runtime': DETERMINISTIC, 'model': 'local-rules', 'effort': 'auto'}
ROLE_GROUPS = (
    {
        'id': 'outer_plan',
        'label': '外层接单与验收',
        'description': '负责接单理解、确认决策板、验收契约与跨阶段协调',
        'roles': ('intake', 'acceptance', 'coordinator'),
    },
    {
        'id': 'advisory',
        'label': '方案规划与顾问',
        'description': '负责方案拆解、双方案比选与高难架构把关',
        'roles': ('lead', 'advisor', 'design_advisor'),
    },
    {
        'id': 'execution',
        'label': '大仓库编码执行',
        'description': '在隔离工作区/worktree 内多轮改码并运行沙箱测试',
        'roles': ('implementer',),
    },
    {
        'id': 'verification',
        'label': '独立复核与验收',
        'description': '只读审阅实物与取证结果，按已批准契约核验成品',
        'roles': ('reviewer',),
    },
    {
        'id': 'steward',
        'label': '旁路复盘管家',
        'description': '默认本机零模型统计，可按需切到轻量模型做归因',
        'roles': ('steward',),
    },
)
EFFORT_LABELS = {'low': '低', 'medium': '中等', 'high': '高', 'xhigh': '超高', 'max': '最高', 'auto': '自动'}
CODEX_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
V3_AGENTS = {
    CODEX: {
        'label': 'Codex', 'provider': 'openai', 'roles': tuple(ROLE_LABELS),
        'models': {'gpt-6.2-sol': 'GPT‑6.2 Sol', 'gpt-6.2-astra': 'GPT‑6.2 Astra'},
        'efforts': ('medium', 'high'),
    },
}
V4_AGENTS = {
    **V3_AGENTS,
    ANTIGRAVITY: {
        'label': 'Google Antigravity', 'provider': 'google', 'roles': tuple(ROLE_LABELS),
        'models': {'gemini-4-hydrogen': 'Gemini 4 Hydrogen'}, 'efforts': ('medium', 'high'),
    },
}
GOOGLE_MODELS = {
    'gemini-4-neon': ('Gemini 4 Neon', ('low', 'medium', 'high', 'xhigh')),
    'gemini-4-carbon': ('Gemini 4 Carbon', ('low', 'medium', 'high')),
    'gemini-4-hydrogen': ('Gemini 4 Hydrogen', ('low', 'medium', 'high', 'xhigh')),
    'claude-sonnet-5-5': ('Claude Sonnet 5.5（Thinking）', ('auto',)),
    'claude-opus-5-5': ('Claude Opus 5.5（Thinking）', ('auto',)),
}
LEGACY_GOOGLE_MODELS = {
    'gemini-4-argon': ('Gemini 4 Argon', ('low', 'medium', 'high')),
    'gemini-3.8-flash': ('Gemini 3.8 Flash', ('low', 'medium', 'high')),
    'gpt-oss-120b': ('GPT-OSS 120B', ('medium',)),
    'claude-sonnet-4-6': ('Claude Sonnet 4.6（Thinking）', ('auto',)),
    'claude-opus-4-6': ('Claude Opus 4.6（Thinking）', ('auto',)),
}
GOOGLE_MODEL_REGISTRY = {**GOOGLE_MODELS, **LEGACY_GOOGLE_MODELS}
V5_AGENTS = {
    CODEX: {**V3_AGENTS[CODEX], 'models': {
        'gpt-6.2-astra': 'GPT‑6.2 Astra', 'gpt-6.2-sol': 'GPT‑6.2 Sol', 'gpt-6.1-terra': 'GPT‑6.1 Terra',
    }, 'efforts': CODEX_EFFORTS},
    ANTIGRAVITY: {**V4_AGENTS[ANTIGRAVITY],
                  'models': {model: spec[0] for model, spec in GOOGLE_MODEL_REGISTRY.items()},
                  'model_efforts': {model: spec[1] for model, spec in GOOGLE_MODEL_REGISTRY.items()}},
}
# 账号能选择的目录与历史档案的合同分开。
CODING_AGENTS = deepcopy(V5_AGENTS)


def selectable_agents(*, include_antigravity=True, include_all_roles=False):
    from .goal_antigravity import available_models, executable
    from .drivers.agy_driver import KNOWN_GOOGLE_MODEL_LABELS, _friendly_model_label

    role_tuple = tuple(ALL_ROLE_LABELS) if include_all_roles else tuple(ROLE_LABELS)
    agents = {}
    if CODEX in CODING_AGENTS:
        agents[CODEX] = {
            **CODING_AGENTS[CODEX],
            'roles': role_tuple,
            'capabilities': {
                'native_workspace': True,
                'large_repo_native': True,
                'zero_api_key': True,
                'summary': '支持大仓库原生多轮读写与沙箱自测（复用本机 Codex 登录）',
            },
        }
    if not include_antigravity or ANTIGRAVITY not in CODING_AGENTS:
        if include_all_roles:
            agents[DETERMINISTIC] = {
                'label': '本机确定性规则',
                'provider': 'local',
                'roles': ('steward',),
                'models': {'local-rules': '本机统计规则（免模型）'},
                'efforts': ('auto',),
                'model_efforts': {'local-rules': ('auto',)},
            }
        return agents
    found = available_models() if executable() is not None else {}
    google = CODING_AGENTS[ANTIGRAVITY]
    offered = {}
    models_out = {}
    # 合并已知模型与账号动态新解锁的任意模型（不再局限于写死白名单）
    for model, efforts in found.items():
        if not efforts:
            continue
        if model in google['model_efforts']:
            valid = tuple(effort for effort in google['model_efforts'][model] if effort in efforts)
            extra = tuple(effort for effort in efforts if effort not in valid)
            offered[model] = valid + extra
        else:
            offered[model] = tuple(efforts.keys())
        models_out[model] = google['models'].get(model) or KNOWN_GOOGLE_MODEL_LABELS.get(model) or _friendly_model_label(model)
    agents[ANTIGRAVITY] = {
        **google,
        'roles': role_tuple,
        'models': models_out,
        'model_efforts': offered,
        'unavailable_models': {model: google['models'][model] for model in GOOGLE_MODELS if model not in offered},
        'capabilities': {
            'sandbox_verify_roles': sorted(ANTIGRAVITY_SANDBOX_VERIFY_ROLES),
            'native_workspace': True,
            'large_repo_native': True,
            'zero_api_key': True,
            'sandbox_strategy': 'single_seatbelt',
            'summary': '双 CLI 平权模式：支持大仓库多轮读写、S2 单层 Seatbelt 沙箱自测与免 API Key（Ultra 5x）',
        },
    }
    if include_all_roles:
        agents[DETERMINISTIC] = {
            'label': '本机确定性规则',
            'provider': 'local',
            'roles': ('steward',),
            'models': {'local-rules': '本机统计规则（免模型）'},
            'efforts': ('auto',),
            'model_efforts': {'local-rules': ('auto',)},
        }
    return agents


def _pick_first_available(agent: dict, preferred: tuple[str, ...]) -> tuple[str, str] | None:
    models = agent.get('models') or {}
    efforts = agent.get('model_efforts') or {}
    for model in preferred:
        if model in models:
            model_effs = efforts.get(model) or agent.get('efforts') or ('medium',)
            chosen_eff = 'high' if 'high' in model_effs else ('medium' if 'medium' in model_effs else model_effs[0])
            return model, chosen_eff
    if models:
        first_model = next(iter(models))
        model_effs = efforts.get(first_model) or agent.get('efforts') or ('medium',)
        return first_model, model_effs[0]
    return None


def build_team_presets(agents: dict) -> list[dict]:
    """根据当前本机实际在线的 Codex / AGY 目录生成一键预设。"""
    codex = agents.get(CODEX) or {}
    agy = agents.get(ANTIGRAVITY) or {}
    presets = [
        {
            'id': 'all_codex',
            'label': '全 Codex',
            'description': '外层与内层全部使用本机 Codex（Sol / Astra），零独立 API Key',
            'available': bool(codex.get('models')),
            'selections': {
                'intake': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'low'},
                'acceptance': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'medium'},
                'coordinator': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'high'},
                'lead': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'medium'},
                'advisor': {'runtime': CODEX, 'model': 'gpt-6.2-astra', 'effort': 'high'},
                'design_advisor': {'runtime': CODEX, 'model': 'gpt-6.2-astra', 'effort': 'high'},
                'implementer': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'medium'},
                'reviewer': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'high'},
                'steward': dict(DEFAULT_STEWARD_ROLE),
            },
        },
    ]
    agy_fast = _pick_first_available(agy, ('gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen'))
    agy_work = _pick_first_available(agy, ('gemini-4-carbon', 'gemini-4-hydrogen', 'gemini-4-neon'))
    agy_deep = _pick_first_available(agy, ('gemini-4-hydrogen', 'gemini-4-carbon', 'gemini-4-neon'))
    if agy_fast and agy_work and agy_deep:
        presets.append({
            'id': 'all_antigravity',
            'label': '全 Antigravity（Ultra 5x）',
            'description': '外层与内层全部走本机 agy CLI（0 次调用 Codex，免独立 API Key）',
            'available': True,
            'selections': {
                'intake': {'runtime': ANTIGRAVITY, 'model': agy_fast[0], 'effort': 'medium' if 'medium' in (agy.get('model_efforts', {}).get(agy_fast[0]) or ()) else agy_fast[1]},
                'acceptance': {'runtime': ANTIGRAVITY, 'model': agy_work[0], 'effort': agy_work[1]},
                'coordinator': {'runtime': ANTIGRAVITY, 'model': agy_deep[0], 'effort': agy_deep[1]},
                'lead': {'runtime': ANTIGRAVITY, 'model': agy_work[0], 'effort': agy_work[1]},
                'advisor': {'runtime': ANTIGRAVITY, 'model': agy_deep[0], 'effort': agy_deep[1]},
                'design_advisor': {'runtime': ANTIGRAVITY, 'model': agy_deep[0], 'effort': agy_deep[1]},
                'implementer': {'runtime': ANTIGRAVITY, 'model': agy_work[0], 'effort': agy_work[1]},
                'reviewer': {'runtime': ANTIGRAVITY, 'model': agy_fast[0], 'effort': agy_fast[1]},
                'steward': dict(DEFAULT_STEWARD_ROLE),
            },
        })
        presets.append({
            'id': 'cross_vendor',
            'label': '跨软件混搭（AGY 执行 + Codex 复核）',
            'description': '接单与编码执行走 Antigravity，高难架构顾问与独立复核走 Codex 交叉把关',
            'available': bool(codex.get('models')),
            'selections': {
                'intake': {'runtime': ANTIGRAVITY, 'model': agy_fast[0], 'effort': agy_fast[1]},
                'acceptance': {'runtime': ANTIGRAVITY, 'model': agy_work[0], 'effort': agy_work[1]},
                'coordinator': {'runtime': CODEX, 'model': 'gpt-6.2-astra', 'effort': 'high'},
                'lead': {'runtime': ANTIGRAVITY, 'model': agy_work[0], 'effort': agy_work[1]},
                'advisor': {'runtime': CODEX, 'model': 'gpt-6.2-astra', 'effort': 'high'},
                'design_advisor': {'runtime': CODEX, 'model': 'gpt-6.2-astra', 'effort': 'high'},
                'implementer': {'runtime': ANTIGRAVITY, 'model': agy_work[0], 'effort': agy_work[1]},
                'reviewer': {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'high'},
                'steward': dict(DEFAULT_STEWARD_ROLE),
            },
        })
    else:
        presets.append({
            'id': 'all_antigravity',
            'label': '全 Antigravity（Ultra 5x）',
            'description': '需先在本机登录 Antigravity CLI 即可启用',
            'available': False,
            'selections': None,
        })
    return presets


def team_options():
    all_agents = selectable_agents(include_all_roles=True)
    return {
        'roles': ROLE_LABELS,
        'role_descriptions': ROLE_DESCRIPTIONS,
        'outer_roles': OUTER_ROLE_LABELS,
        'outer_role_descriptions': OUTER_ROLE_DESCRIPTIONS,
        'steward_roles': STEWARD_ROLE_LABELS,
        'steward_role_descriptions': STEWARD_ROLE_DESCRIPTIONS,
        'all_roles': ALL_ROLE_LABELS,
        'all_role_descriptions': ALL_ROLE_DESCRIPTIONS,
        'role_groups': [dict(group, roles=list(group['roles'])) for group in ROLE_GROUPS],
        'efforts': EFFORT_LABELS,
        'defaults': new_team_profile(),
        'outer_defaults': deepcopy(DEFAULT_OUTER_ROLES),
        'steward_default': dict(DEFAULT_STEWARD_ROLE),
        'agents': selectable_agents(),
        'all_agents': all_agents,
        'presets': build_team_presets(all_agents),
    }


def _is_default_choice(role, choice):
    if role in ROLE_LABELS:
        return (choice['runtime'] == ROUTER_TEAM['runtime']
                and choice['model'] == ROUTER_TEAM['roles'][role]
                and not choice['effort'])
    if role in DEFAULT_OUTER_ROLES:
        base = DEFAULT_OUTER_ROLES[role]
        return (choice['runtime'] == base['runtime']
                and choice['model'] == base['model']
                and choice['effort'] in ('', base['effort']))
    if role == 'steward':
        return (choice['runtime'] == DEFAULT_STEWARD_ROLE['runtime']
                and choice['model'] == DEFAULT_STEWARD_ROLE['model'])
    return False


def validate_default_selections(selections):
    if selections is None:
        return None
    profile = new_team_profile(selections)
    cleaned = {
        role: deepcopy(choice) for role, choice in profile['selections'].items()
        if not _is_default_choice(role, choice)
    }
    if not cleaned:
        return None
    # 若原配置属于 v7 双 CLI 平权档案且含非默认配置，保留一个外层锚点，防止重读后静默退化回旧版 v6。
    if profile.get('version') == UNIFIED_CLI_PARITY_VERSION and not _needs_unified_v7(cleaned):
        for anchor in ('intake', 'steward'):
            if anchor in profile['selections']:
                cleaned[anchor] = deepcopy(profile['selections'][anchor])
                break
    return cleaned


def _needs_unified_v7(selections, *, unified=False):
    if unified:
        return True
    if not isinstance(selections, dict):
        return False
    if set(selections.keys()) - set(ROLE_LABELS.keys()):
        return True
    for choice in selections.values():
        if isinstance(choice, dict):
            rt = choice.get('runtime')
            model = choice.get('model')
            if rt == DETERMINISTIC:
                return True
            if rt == ANTIGRAVITY and model not in V5_AGENTS[ANTIGRAVITY]['models']:
                return True
            if rt == CODEX and model not in V5_AGENTS[CODEX]['models']:
                return True
    return False


def new_team_profile(selections=None, *, unified=False):
    if selections is None:
        return deepcopy(PROFILES[CURRENT_VERSION])
    mixed = isinstance(selections, dict) and any(
        isinstance(choice, dict) and choice.get('runtime') == ANTIGRAVITY
        for choice in selections.values()
    )
    use_v7 = _needs_unified_v7(selections, unified=unified)
    if use_v7:
        agents = selectable_agents(include_antigravity=mixed, include_all_roles=True)
        profile = _selected_profile(selections, agents, version=UNIFIED_CLI_PARITY_VERSION)
    else:
        version = SANDBOX_VERIFICATION_VERSION if mixed else CATALOGUE_VERSION
        profile = _selected_profile(selections, selectable_agents(include_antigravity=mixed), version=version)
    if not supported(profile):
        raise ValueError('当前工单版本尚未登记这组小队选项')
    return profile


def _selected_profile(selections, agents, *, version=SELECTED_VERSION):
    profile = deepcopy(ROUTER_TEAM)
    allowed_roles = ALL_ROLE_LABELS if version == UNIFIED_CLI_PARITY_VERSION else ROLE_LABELS
    if type(selections) is not dict or not selections or selections.keys() - allowed_roles.keys():
        raise ValueError('小队配置须选择有效的角色')
    profile.update(version=version, role_runtimes={}, selections=deepcopy(selections))
    if version == UNIFIED_CLI_PARITY_VERSION:
        # 补齐默认外层与旁路配置，随后按 selections 逐项覆写
        for role, base in DEFAULT_OUTER_ROLES.items():
            profile['roles'][role] = base['model']
            profile['role_runtimes'][role] = base['runtime']
            profile['efforts'][role] = base['effort']
        profile['roles']['steward'] = DEFAULT_STEWARD_ROLE['model']
        profile['role_runtimes']['steward'] = DEFAULT_STEWARD_ROLE['runtime']
        profile['efforts']['steward'] = DEFAULT_STEWARD_ROLE['effort']
    for role, choice in selections.items():
        if (type(choice) is not dict or set(choice) != {'runtime', 'model', 'effort'}
                or not all(isinstance(value, str) for value in choice.values())):
            raise ValueError('小队配置须包含 Coding Agent、模型和思考强度')
        runtime, model, effort = (choice[key] for key in ('runtime', 'model', 'effort'))
        agent = agents.get(runtime)
        permitted = agent.get('model_efforts', {}).get(model, agent['efforts']) if agent else ()
        default_rt = DEFAULT_OUTER_ROLES[role]['runtime'] if role in DEFAULT_OUTER_ROLES else (
            DEFAULT_STEWARD_ROLE['runtime'] if role == 'steward' else ROUTER_TEAM['runtime']
        )
        if (agent is None
                or role not in agent['roles'] or model not in agent['models']
                or (effort and effort not in permitted)
                or (not effort and (runtime != default_rt
                    or role_effort(profile, role, '') not in permitted))):
            raise ValueError('所选 Agent、模型或推理强度当前不可用，请刷新小队设置')
        profile['role_runtimes'][role] = runtime
        profile['roles'][role] = model
        if runtime == ANTIGRAVITY and version == SELECTED_VERSION:
            profile['version'] = MIXED_VERSION
        if effort:
            profile['efforts'][role] = effort
            if role == 'lead':
                profile['comparison_lead_effort'] = effort
    return profile


def _supported_v7(profile):
    from .drivers.base import SAFE_MODEL_SLUG_RE, VALID_EFFORTS
    selections = profile.get('selections')
    if type(selections) is not dict or not selections or selections.keys() - ALL_ROLE_LABELS.keys():
        return False
    # v7 支持动态发现的模型：只验证合法 runtime、安全 slug 正则、合法 effort，并核对快照一致性
    synth_agents = {
        CODEX: {'roles': tuple(ALL_ROLE_LABELS), 'models': {}, 'efforts': CODEX_EFFORTS, 'model_efforts': {}},
        ANTIGRAVITY: {'roles': tuple(ALL_ROLE_LABELS), 'models': {}, 'efforts': VALID_EFFORTS, 'model_efforts': {}},
        DETERMINISTIC: {'roles': ('steward',), 'models': {'local-rules': 'local-rules'}, 'efforts': ('auto',), 'model_efforts': {'local-rules': ('auto',)}},
    }
    for role, choice in selections.items():
        if (type(choice) is not dict or set(choice) != {'runtime', 'model', 'effort'}
                or not all(isinstance(v, str) for v in choice.values())):
            return False
        rt, model, effort = choice['runtime'], choice['model'], choice['effort']
        if rt not in synth_agents or role not in synth_agents[rt]['roles']:
            return False
        if rt == DETERMINISTIC:
            if model != 'local-rules' or effort not in ('', 'auto'):
                return False
        else:
            if not SAFE_MODEL_SLUG_RE.fullmatch(model):
                return False
            if effort and effort not in synth_agents[rt]['efforts']:
                return False
            synth_agents[rt]['models'][model] = model
    try:
        expected = _selected_profile(selections, synth_agents, version=UNIFIED_CLI_PARITY_VERSION)
        return profile == expected
    except ValueError:
        return False


def supported(profile):
    if not isinstance(profile, dict) or type(profile.get('version')) is not int:
        return False
    version = profile['version']
    if version in PROFILES:
        return profile == PROFILES[version]
    if version == UNIFIED_CLI_PARITY_VERSION:
        return _supported_v7(profile)
    registry = {SELECTED_VERSION: V3_AGENTS, MIXED_VERSION: V4_AGENTS, CATALOGUE_VERSION: V5_AGENTS,
                SANDBOX_VERIFICATION_VERSION: V5_AGENTS}.get(version)
    if registry is None or 'selections' not in profile:
        return False
    try:
        expected = _selected_profile(profile['selections'], registry,
                                     version=version if version >= CATALOGUE_VERSION else SELECTED_VERSION)
        return profile == expected and (version != SANDBOX_VERIFICATION_VERSION or uses_antigravity(expected))
    except ValueError:
        return False


def role_effort(profile, role, previous, route=None):
    if role == 'lead' and route == 'compare' and 'comparison_lead_effort' in profile:
        return profile['comparison_lead_effort']
    return profile.get('efforts', {}).get(role, previous)


def role_runtime(profile, role):
    return profile.get('role_runtimes', {}).get(role, profile['runtime'])


def outer_role_selection(profile, role):
    """获取外层角色（intake / acceptance / coordinator）在冻结配置下的 (runtime, model, effort)。"""
    role_key = {'intake_assessor': 'intake', 'acceptance_designer': 'acceptance', 'goal_coordinator': 'coordinator'}.get(role, role)
    base = DEFAULT_OUTER_ROLES.get(role_key, {'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'medium'})
    if not isinstance(profile, dict) or profile.get('version') != UNIFIED_CLI_PARITY_VERSION:
        return base['runtime'], base['model'], base['effort']
    rt = (profile.get('role_runtimes') or {}).get(role_key, base['runtime'])
    model = (profile.get('roles') or {}).get(role_key, base['model'])
    effort = (profile.get('efforts') or {}).get(role_key, base['effort'])
    return rt, model, effort


def required_providers(profile):
    from .drivers.registry import required_providers as _req
    return _req(profile)


def uses_codex(profile):
    return 'codex' in required_providers(profile)


def uses_antigravity(profile):
    return 'antigravity' in required_providers(profile)


def role_capabilities(profile, role):
    """返回指定角色在当前冻结配置下获准使用的工具能力边界。"""
    runtime = role_runtime(profile, role)
    writable = role in ('lead', 'implementer')
    if runtime == ANTIGRAVITY:
        if profile.get('version') == UNIFIED_CLI_PARITY_VERSION:
            return {
                'runtime': runtime,
                'read_workspace': True,
                'write_workspace': writable,
                'sandbox_verify': False,
                'native_workspace': True,
                'shell': writable,
            }
        return {
            'runtime': runtime,
            'read_workspace': True,
            'write_workspace': writable,
            'sandbox_verify': (profile['version'] == SANDBOX_VERIFICATION_VERSION
                               and role in ANTIGRAVITY_SANDBOX_VERIFY_ROLES),
            'native_workspace': False,
            'shell': False,
        }
    return {
        'runtime': runtime,
        'read_workspace': True,
        'write_workspace': writable,
        'sandbox_verify': True,
        'native_workspace': True,
        'shell': True,
    }


def _codex_turn(**kwargs):
    from .goal_app_server import invoke
    kwargs.pop('sandbox_verify', None)
    kwargs.pop('native_workspace', None)
    return invoke(**kwargs)


def _antigravity_turn(**kwargs):
    if kwargs.pop('native_workspace', False):
        from .drivers.agy_driver import AgyDriver
        from .drivers.base import DriverRequest, MODE_WORKSPACE_RO, MODE_WORKSPACE_RW
        mode = MODE_WORKSPACE_RW if kwargs.get('sandbox') == 'workspace-write' else MODE_WORKSPACE_RO
        req = DriverRequest(
            role=kwargs.get('role', 'worker'),
            mode=mode,
            model=kwargs['model'],
            effort=kwargs['effort'],
            prompt=kwargs['prompt'],
            schema=kwargs['schema'],
            workspace=kwargs['workspace'],
            output_dir=kwargs['output_dir'],
            deadline=kwargs['deadline'],
            launch_gate=kwargs.get('launch_gate', None) or (lambda: __import__('contextlib').nullcontext()),
            read_challenge=kwargs.get('read_challenge'),
        )
        return AgyDriver().invoke(req)
    from .goal_antigravity import invoke
    return invoke(**kwargs)


# 新 coding agent 在此登记同一调用契约的适配器；保持只读/写入、时限和实物回执的语义。
ROLE_ADAPTERS = {'codex-app-server': _codex_turn, ANTIGRAVITY: _antigravity_turn}


def invoke_role(profile, role, **kwargs):
    if not supported(profile) or role not in profile['roles']:
        raise ValueError('无法识别本单冻结的角色配置')
    sandbox = kwargs.get('sandbox')
    if sandbox not in ('read-only', 'workspace-write') or (sandbox == 'workspace-write' and role not in ('lead', 'implementer')):
        raise ValueError('该角色未获所请求的工作区权限')
    runtime = role_runtime(profile, role)
    adapter = ROLE_ADAPTERS.get(runtime)
    if adapter is None:
        raise ValueError('本机尚未安装本单指定的角色执行器')
    if runtime == ANTIGRAVITY:
        caps = role_capabilities(profile, role)
        if caps.get('native_workspace'):
            kwargs = {**kwargs, 'native_workspace': True, 'role': role}
            kwargs.pop('sandbox_verify', None)
        else:
            allowed = caps['sandbox_verify']
            requested = kwargs.get('sandbox_verify', allowed)
            if type(requested) is not bool or (requested and not allowed):
                raise ValueError('该角色未获本机沙箱自测授权')
            kwargs = {**kwargs, 'sandbox_verify': requested}
    return adapter(model=profile['roles'][role], **kwargs)


def codex_models():
    return set(V5_AGENTS[CODEX]['models']) | {
        model for profile in PROFILES.values() for role, model in profile['roles'].items()
        if role_runtime(profile, role) == 'codex-app-server'
    }
