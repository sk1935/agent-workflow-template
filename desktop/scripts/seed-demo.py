#!/usr/bin/env python3
"""Fictional Chinese decision-desk fixtures, created only through public Store actions."""

import argparse
import hashlib
import json
from pathlib import Path
import re

from agent_workflow import Conflict, Store


def seed(root: Path, me: str):
    root = root.resolve()
    database = root / 'state' / 'workflow.sqlite3'
    if database.exists() or database.is_symlink():
        raise Conflict('目标已有状态库，拒绝覆盖。')
    if re.fullmatch(r'human:\S.{0,63}', me) is None:
        raise ValueError('请提供有效 human: 身份。')
    outbox = root / 'outbox'
    outbox.mkdir(parents=True, exist_ok=True)
    owner = 'owner:演示负责人'
    with Store(root) as store:
        def task(identity, objective, assigned=owner):
            store.create_task(identity, objective='【虚构演示】' + objective, owner=assigned,
                              destination='folder:' + str(outbox), event_id='seed:' + identity, actor=me)
            store.add_requirement(identity, actor=assigned, text='仅使用虚构信息，保存可核对的中文样本。',
                                   source='seed:说明', request_key='requirement:' + identity)

        def output(identity, filename):
            assigned = store.task(identity)['owner']
            run = store.queue_run(identity, actor=assigned, request_key='run:' + identity)
            claimed = store.claim_run(run['id'], worker='worker:演示执行者')
            return store.complete_run(run['id'], token=claimed['token'], filename=filename,
                                       content='# 虚构演示成果\n\n这不是实际业务数据。\n任务：' + identity + '\n',
                                       handoff='中文样本已保存，请负责人检查实际文件。')

        def approved(identity, filename):
            artifact = output(identity, filename)
            approval = store.approve(identity, artifact['id'], actor=store.task(identity)['owner'])
            return artifact, approval

        task('TASK-AUTH', '等待授权发送月度简报')
        approved('TASK-AUTH', '月度简报.md')
        task('TASK-QUESTION', '确认调研方向')
        store.ask_question('TASK-QUESTION', actor=owner, question='这份虚构调研先比较哪一项？',
                            options=['续航', '重量', '价格'], request_key='question:方向')
        task('TASK-REVIEW', '由你验收活动提案', me)
        output('TASK-REVIEW', '活动提案.md')
        task('TASK-BLOCKED', '处理未发送的库存摘要')
        _, approval = approved('TASK-BLOCKED', '库存摘要.md')
        delivery = store.prepare_delivery(approval['id'], authorized_by=me)
        store.begin_send(delivery['id'])
        store.record_send_result(delivery['id'], outcome='not_sent', evidence_id='seed:虚构的发送前阻塞')
        task('TASK-CHECK', '核对未确认的产品说明')
        _, approval = approved('TASK-CHECK', '产品说明.md')
        delivery = store.prepare_delivery(approval['id'], authorized_by=me)
        store.begin_send(delivery['id'])
        store.record_send_result(delivery['id'], outcome='uncertain', evidence_id='seed:模拟中断，尚无接收证据')
        task('TASK-INPUT', '接管后处理收到的反馈')
        store.submit_input('TASK-INPUT', actor=me, text='请增加一个虚构的轻量方案。', request_key='input:反馈')
        store.reassign_owner('TASK-INPUT', actor=me, new_owner=me, reason='明确接管此演示任务。')
        task('TASK-WAIT', '等待样本资料')
        store.set_control('TASK-WAIT', actor=owner, status='waiting_input', reason='尚缺虚构样本清单。')
        task('TASK-PAUSE', '暂缓汇总计划')
        store.human_control('TASK-PAUSE', actor=me, status='paused', reason='先处理其他演示任务。')
        task('TASK-DELIVERED', '已送达的中文样本')
        artifact, approval = approved('TASK-DELIVERED', '已送达样本.md')
        delivery = store.prepare_delivery(approval['id'], authorized_by=me)
        store.begin_send(delivery['id'])
        target = outbox / '已送达样本.md'
        with target.open('xb') as destination:
            destination.write((root / artifact['path']).read_bytes())
        store.record_send_result(delivery['id'], outcome='uncertain', evidence_id='seed:已写入演示接收文件')
        store.record_receipt(delivery['id'], sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                              destination=approval['destination'], evidence_id='seed:重读演示接收文件')
        task('TASK-RUNNING', '正在整理的虚构清单')
        run = store.queue_run('TASK-RUNNING', actor=owner, request_key='run:正在整理')
        store.claim_run(run['id'], worker='worker:演示执行者')
        return {'root': str(root), 'tasks': len(store.list_tasks()), 'me': me, 'fictional': True}


def main():
    parser = argparse.ArgumentParser(description='创建虚构中文工作台演示数据；拒绝覆盖已有库。')
    parser.add_argument('root', type=Path)
    parser.add_argument('--me', default='human:Ethan')
    args = parser.parse_args()
    try:
        print(json.dumps(seed(args.root, args.me), ensure_ascii=False))
    except (Conflict, ValueError, OSError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
