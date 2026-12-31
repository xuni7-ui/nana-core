"""Small local display; never authority, delivery or another context builder."""
def provider_notice(code: str) -> str:
    """Human-readable operational notice; never model speech or an outcome."""
    reasons = {
        'PROVIDER_HOURLY_BUDGET': '过去一小时的模型调用额度已达到设定上限。',
        'PROVIDER_DAILY_BUDGET': '过去24小时的模型调用额度已达到设定上限。',
        'PROVIDER_PROFILE_DAILY_BUDGET': '这个模型服务过去24小时的调用额度已达到设定上限。',
        'PROVIDER_TOTAL_CALL_BUDGET': '本次授权的模型调用次数已经用完。',
        'PROVIDER_TOTAL_RESERVED_COST_BUDGET': '本次授权的可用预算不足。',
        'COGNITION_DAILY_BUDGET': '本周期的模型调用次数已达到设定上限。',
        'COGNITION_BYTE_BUDGET': '本周期的模型总用量已达到设定上限。',
        'COGNITION_COST_BUDGET': '本周期的模型费用预留已达到设定上限。',
        'BUDGET_DENIED': '当前模型的预算或用量设置还不能支持这次请求。',
        'REMOTE_COST_RESERVATION_REQUIRED': '模型调用预算还没有启用。',
        'PROVIDER_UNCONFIGURED': '还没有配置可用的聊天模型。',
        'RUNTIME_PROVIDER_UNBOUND': '模型设置已保存，运行中的连接还未启用。',
        'SECRET_UNAVAILABLE': '模型凭据尚未安全绑定。',
        'PROVIDER_EMPTY_DRAFT': '这次模型没有返回可用的回复。',
        'PROVIDER_STREAM_INTERRUPTED_BILLING_UNKNOWN': '回复传输中断，这次结果和费用仍待核对；不会自动重发原请求。',
        'STALE_STREAM_CONTEXT': '生成期间来源状态已经变化，这次临时草稿未被采用。',
        'PROVIDER_TIMEOUT_BILLING_UNKNOWN': '这次回复超时，结果和费用仍待核对；不会自动重发。',
        'PROVIDER_WORKER_UNRESOLVED': '先前的模型请求仍在处理中，结果还不能确认。',
        'PROVIDER_WORKER_BOUND_PRE_DISPATCH': '仍有模型请求在处理中，这次没有再发出调用。',
        'PREEMPTED_NO_AUTOMATIC_RETRY': '生成过程已让位给新的输入，原请求结果仍待核对。',
        'WIRE_RESERVATION_CHANGED_NO_DISPATCH': '发送前的用量校验未通过，这次没有发出模型请求。',
        'COGNITION_SOURCE_OUTSIDE_CONTEXT_BUDGET': '准备回答所需的信息超出了当前设置的容量。',
        'INSUFFICIENT_CONTEXT_BUDGET': '准备回答所需的信息超出了当前设置的容量。',
        'PERSON_SELF_CONTEXT_BUDGET': '准备回答所需的信息超出了当前设置的容量。',
        'DIALOGUE_PRIVACY_DENIED': '这段内容超出了当前模型获准读取的范围。',
    }
    return reasons.get(code, '这次暂时无法生成回复，请查看模型状态。')


def _platform_status(runtime):
    rows = [f"运行中配置版本 {runtime['configuration_revision']}，本次查询未访问平台。"]
    checks = {
        'LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED': '本地读取检查通过，账号未探测',
        'SURFACE_RESTART_REQUIRED': '入口配置待重启',
        'QQ_CHANNEL_DISABLED_OR_NOT_AUTHORIZED': '通道关闭或未获读取许可',
        'SURFACE_PRIVACY_NOT_BOUND': '入口未绑定当前隐私范围',
        'QQ_CREDENTIAL_UNAVAILABLE': '凭据不可用',
        'QQ_INBOUND_HOURLY_CEILING': '当前小时读取额度不足',
        'BUDGET_EXHAUSTED': '读取预算不足',
        'QQ_CANONICAL_ACTIVATION_REQUIRED': '缺少平台激活记录',
        'QQ_PRIVATE_MEMORY_BINDING_AMBIGUOUS': '私聊绑定重复',
        'QQ_BINDING_REFRESH_REQUIRED': '通道配置已变化，等待运行端刷新',
        'QQ_BINDING_UNVERIFIED': '本地绑定尚未核实',
    }
    for channel in runtime['channels']:
        sending = '已配置发送，仍须运行时授权' if channel['send_configured'] else '未配置发送'
        enabled = '已启用' if channel['enabled'] else '未启用'
        rows.append(f"{channel['platform']} / {channel['channel_id']}  {enabled}，{sending}")
        if channel['platform'] != 'qq':
            continue
        gate = channel['qq_next_read_check']
        rows.append('  读取检查  ' + checks.get(gate, gate))
        if gate in {'QQ_BINDING_REFRESH_REQUIRED', 'QQ_BINDING_UNVERIFIED'}:
            rows.append('  当前无法确认此通道的读取和留存权限，请刷新后再核对。')
            continue
        if channel['qq_private_memory_binding'] == 'QQ_PRIVATE_MEMORY_BINDING_AMBIGUOUS':
            rows.append('  私聊绑定重复，无法确认记忆归属。')
        summary = '已授权' if channel['shared_summary_read_authorized'] else '未授权'
        notes = '已授权' if channel['shared_project_notes_read_authorized'] else '未授权'
        rows.append(f'  读取授权配置  共享摘要{summary}，项目笔记{notes}')
        if gate != 'LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED':
            rows.append('  当前无法读取新消息。')
            if channel.get('qq_read_capacity') == 'QQ_INBOUND_HOURLY_CEILING':
                release = channel.get('qq_hourly_release_at_us')
                if release is None:
                    rows.append('  每小时读取上限设为零，等待不会恢复额度。')
                else:
                    from datetime import datetime, timezone
                    # Round up, since the oldest reservation still counts
                    # at the exact hour boundary.
                    when = datetime.fromtimestamp((release + 999999) // 1000000, timezone.utc)
                    rows.append(f'  按当前记录，小时额度最早在 {when:%Y-%m-%d %H:%M:%S} UTC 腾出。')
        else:
            eligible = channel['qq_next_message_memory']
            available = [label for key, label in (('READ_SHARED_SUMMARY', '共享摘要'),
                         ('READ_PROJECT_NOTES', '项目笔记')) if key in eligible]
            rows.append('  新消息可按需读取  ' + '、'.join(available) if available
                        else '  新消息不读取共享摘要或项目笔记。')
        summary = ('须逐条确认指定话题摘要' if channel['host_shared_project_summary'] ==
                   'EXPLICIT_TOPIC_SUMMARY_REQUIRED' else '摘要写入不可用')
        raw = ('须逐条确认保留原文' if channel['host_single_message_retention'] ==
               'EXPLICIT_PROJECT_CONFIRMATION_REQUIRED' else '原文留存不可用')
        rows.append(f'  成功读取后的留存条件  默认仅临时上下文，{summary}，{raw}')
        if channel.get('qq_summary_receipt') == 'LOCAL_LOOKUP':
            rows.append('  用 qq-private-project-receipt --json 指定 purpose=LOCATE_SUMMARY 可找回本条获准摘要编号。')
        video = channel.get('qq_video_reply_status')
        if channel.get('qq_retained_correction') == 'CURRENT_RECEIPT_REQUIRED':
            scope = '笔记查找或共同观影回复' if video == 'INBOX_AND_MESSAGE_RECEIPT' else '笔记查找'
            rows.append(f'  可用 qq-private-project-receipt --json 查询已留存的{scope}。')
            rows.append('  笔记查找凭当前配置版本的有效回执用 qq-private-project-correction 更正，无需重读 QQ。')
        if channel.get('qq_withdrawal_receipt') == 'LOCAL_LOOKUP':
            rows.append('  逐条确认保留的私聊可用 qq-private-project-receipt --json 指定 purpose=LOCATE_FOR_WITHDRAWAL 定位原消息，撤回由管理员另行执行。')
        if video == 'OWNER_RESTART_REQUIRED':
            rows.append('  共享陪伴配置待运行端重启，当前无法查询共同观影回复回执。')
        elif video == 'SHARED_PRESENCE_DISABLED':
            rows.append('  共同观影回复回执未启用，共享陪伴已关闭。')
        elif video == 'TOPIC_SUMMARY_REQUIRED':
            rows.append('  共同观影回复回执未启用，缺少指定话题的摘要读取授权。')
        elif video in {'INBOX_ONLY', 'INBOX_AND_MESSAGE_RECEIPT'}:
            rows.append('  共享收件箱仅显示关联到主动分享候选的共同观影回复状态，不证明送达或用户同意继续分享。')
            if video == 'INBOX_AND_MESSAGE_RECEIPT':
                rows.append('  没有主动分享候选时，已保留的同片私聊回复可凭原消息回执查询。')
    if not runtime['channels']:
        rows.append('未配置平台通道。')
    return '\n'.join(rows)


def private_qq_receipt(result):
    """Describe only this no-send request, never infer a prior turn's delivery."""
    if result.get('delivery') == 'UNKNOWN_INPUT_ADMISSION_NO_AUTORETRY':
        return '原消息处理结果待核对，留存与送达均未确认。不会自动重试。'
    rows = []
    if result.get('receipt') == 'UNAVAILABLE':
        return '未查到当前可用的本地回执。本次未读取或发送 QQ 消息。'
    if result.get('receipt') == 'CURRENT':
        rows.append('已查到本地回执，未重读 QQ 消息。')
        if result.get('summary_memory_id'):
            rows.append('已定位当前摘要。可用 --json 的 summary_memory_id 更正或撤回摘要。本次未修改记录。')
        if result.get('message_memory_id'):
            rows.append('已定位原消息，尚未撤回。管理员可用 --json 返回的 message_memory_id 作为 WITHDRAW 的 target_id。')
    elif result.get('retention') == 'ALREADY_REVIEWED_NO_REPLAY':
        rows.append('此前已处理，本次未重读或补存。')
        if result.get('summary_memory_ids'):
            rows.append('此前确认的摘要仍可用。')
    elif result.get('raw_body_persisted') is True:
        rows.append('已按本次确认保留私聊原文。')
    elif result.get('raw_body_persisted') is False:
        rows.append('已保存指定话题的摘要，未保留原文。' if result.get('summary_memory_ids')
                    else '本次仅用临时上下文，未保存摘要或原文。')
    else:
        rows.append('留存情况待核对。')
    if result.get('shared_video_reply') == 'RETAINED_REPLY':
        rows.append('已在本地保留共同观影回复。此记录不能证明对方收到回复或愿意继续聊。')
    if result.get('judgment') == 'ASK':
        rows.append('需要进一步确认。')
    basis = {'LEARNED_METHOD': '按已学方法查到笔记。', 'SAVED_NOTE': '查到已存笔记。',
             'CONFIRMED_LINK': '查到经更正确认的笔记。'}
    if result.get('recall_basis') in basis:
        rows.append(basis[result['recall_basis']])
    feedback = result.get('recall_feedback')
    stages = {'QUALIFIED_PRACTICE': '练习', 'QUALIFIED_EVALUATION': '独立评价', 'QUALIFIED_TRANSFER': '迁移验证'}
    if feedback == 'SAVED_NOT_QUALIFIED':
        rows.append('已记录本次查找的更正。学习效果需另行验证。')
    elif feedback == 'CORRECTED_METHOD_SUSPENDED':
        rows.append('本次选错笔记的方法经复核已暂停使用。你指定的笔记内容未变。')
    elif feedback == 'LEARNED_PREDICTION_CORRECTED':
        rows.append('本次已学方法选错了笔记。已按你的更正关联另一条已有笔记，原笔记内容未变。')
    elif feedback in stages:
        rows.append(f'本次更正用于{stages[feedback]}。相关方法已通过独立评价与迁移验证。')
        if result.get('recall_reuse') == 'RETAINED_QQ_REPLY':
            rows.append('本地记录显示，该方法已用于后续私聊回复。送达情况和回答是否正确仍需确认。')
        else:
            rows.append('实际使用情况请查看后续查找回执。')
    if result.get('recall_exchange_id'):
        rows.append('可直接指定已有项目笔记，也可以明确保存新笔记。')
    if result.get('recall_exchange_id') or result.get('recall_review') == 'LINK_DIFFERENT_EXISTING_NOTE':
        rows.append('可用机器回执中的编号，通过 qq-private-project-correction 更正本次查找。')
    rows.append('本次未向 QQ 发送消息。' if result.get('external_delivery') is False
                else '本次送达情况待核对。')
    return ''.join(rows)


def display(value):
    if 'platform_runtime' in value and len(value) == 1:
        return _platform_status(value['platform_runtime'])
    if 'life' in value:
        b=value['life'];rows=['生活视图（派生/非第二记忆） '+b['identity_id'],b['first_life_experience_ready']]
        rows.extend(m['task_type']+' | '+m['source_path']+' | '+m['state']+' | '+m['source_state'] for m in b['materials'])
        rows.extend('已核验工作法 '+str(x['method'])+' | '+x['state']+' | 来源 '+str(x['evidence_record_id']) for x in b['learning'])
        rows.extend('隔离技能 '+x['task']+' | '+x['record_id']+' | 未安装外部插件' for x in b['skills'])
        rows.append('成果目录 '+b['report_directory']);rows.append('可分享经历 '+str(len(b['shared_context']))+'（候选，不自动发送）')
        rows.extend(x['kind']+' | '+x['phase'] for x in b['journal']['entries'][:6])
        return '\n'.join(rows)
    if 'dialogue' in value:
        d=value['dialogue']
        if 'text' not in d:return d.get('state','等待处理')
        if d['text'] is None:return '本条已审阅，未单独生成回复。'
        prefix='[模型候选，尚未完成真实质量验证] ' if d['render_state']=='UNVERIFIED_MODEL_WORDING' else ''
        return prefix+d['text']+'\n  ['+d['mode']+'; '+d['provider_state']+']'
    if 'approved_sources' in value:
        return '\n'.join(x['filename']+' | '+x['support_state']+' | '+str(x['source_memory_id'] or '尚无来源记忆') for x in value['approved_sources'])
    if 'view' in value:
        v=value['view'];living=v['living_self'];resources=v['resources']
        goals=', '.join(g['state'] for g in v['goals']) or '无'
        lessons=', '.join(j['state'] for j in value['learning']) or '无'
        sending = {'DISABLED': '外部发送关闭。',
                   'CONFIGURED_REQUIRES_RUNTIME_AUTHORITY': '有通道已配置发送，仍须运行时授权。'
                   }.get(value.get('external_social_delivery'), '外部发送配置未核实。')
        budget = value.get('provider_readiness', {}).get('budget', {})
        return '\n'.join(('主体 '+value['identity_id'],value['provider']+' | 自主活动 '+value['autonomy'],
            '当前 '+living['current_activity']+' | 目标 '+goals+' | 学习 '+lessons,
            '模型调用 '+str(resources['calls'])+' | 待核验调用 '+str(resources['unresolved_calls']),
            '报告: '+(', '.join(value['reports']) or '尚无'), '来源记忆: '+(', '.join(living['source_memory_ids'][-4:]) or '尚无'),
            *((budget['block_message'],) if budget.get('block_message') else ()),
            sending + '/platforms 查看通道，/help 查看命令。'))
    if value.get('state')=='STARTED':
        r=value['resources'];return '独立主体已启动：'+value['identity_id']+'\n'+value['mode']+'；无需 AstrBot/QQ。\n内存上限 '+str(r['memory_address_space_limit_mb'])+' MiB；CPU affinity '+str(r['affinity_cpus'])+'；cgroup quota '+r['cgroup_cpu_max']+'\n可以直接输入一句话，或 /help。空闲时仅处理已批准的材料。'
    if value.get('state')=='STOPPING':return '已保存并退出；主体 '+value['summary']['identity_id']+'；报告 '+str(len(value['summary']['reports']))+' 份。'
    if value.get('activity'):
        return '活动：'+str(value.get('maintenance_stage') or value.get('intention'))+'；判断 '+str(value.get('judgment') or '维护切片')
    if 'commands' in value:return '\n'.join(value['commands'])+'\n普通文本直接输入；默认没有真实模型。'
    if value.get('state')=='INITIALIZED':return '初始化完成：'+value['identity_id']+'\n配置：'+value['config']+'\n使用 run --home 同一目录启动。'
    return __import__('json').dumps(value,ensure_ascii=False)
