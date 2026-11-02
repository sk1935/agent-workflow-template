"""Derived attention and available human actions, never another approval authority."""

from pathlib import Path

from .channels import channel_for
from .errors import Conflict

KINDS = ('authorize_delivery', 'answer_question', 'review_output', 'delivery_blocked',
         'check_delivery', 'handle_input', 'waiting_input', 'paused')


def sort_key(item):
    return KINDS.index(item['kind']), item['since']


def intact(store, artifact):
    try:
        store._check_artifact(artifact)
        return True
    except (Conflict, OSError, ValueError):
        return False


def _current(snapshot):
    task = snapshot['task']
    runs = {r['id']: r for r in snapshot['runs']}
    artifacts = [a for a in snapshot['artifacts'] if runs[a['run_id']]['revision'] == task['revision']
                 and runs[a['run_id']]['status'] == 'completed']
    approvals = [a for a in snapshot['approvals'] if a['status'] == 'valid' and a['revision'] == task['revision']]
    return artifacts, approvals


def _delivery_since(snapshot, delivery):
    return next((e['created_at'] for e in reversed(snapshot['events'])
                 if e['kind'].startswith('delivery.') and e['payload'].get('id') == delivery['id']),
                next(a['created_at'] for a in snapshot['approvals'] if a['id'] == delivery['approval_id']))


def attention(store, *, me, project) -> list[dict]:
    items = []
    for task in store.list_tasks():
        snap = store.snapshot(task['id'])
        def add(kind, identity, since, detail):
            items.append({'key': f"{kind}:{project}:{task['id']}:{identity}", 'kind': kind,
                          'project': project, 'task_id': task['id'], 'object_id': str(identity),
                          'objective': task['objective'], 'task_status': task['status'], 'owner': task['owner'],
                          'since': since, 'detail': detail})
        current_artifacts, approvals = _current(snap)
        by_artifact = {a['id']: a for a in snap['artifacts']}
        by_approval = {a['id']: a for a in snap['approvals']}
        for delivery in snap['deliveries']:
            if delivery['status'] in ('sending', 'uncertain'):
                approval = by_approval[delivery['approval_id']]
                add('check_delivery', delivery['id'], _delivery_since(snap, delivery),
                    {'delivery_id': delivery['id'], 'approval_id': approval['id'], 'status': delivery['status'],
                     'destination': approval['destination'], 'evidence': delivery['evidence_id']})
        if task['status'] == 'cancelled':
            continue
        deliveries = {d['approval_id']: d for d in snap['deliveries']}
        for approval in approvals:
            delivery = deliveries.get(approval['id'])
            if task['status'] == 'approved' and (delivery is None or delivery['status'] == 'queued'):
                artifact = by_artifact[approval['artifact_id']]
                detail = {'approval_id': approval['id'], 'artifact_id': artifact['id'],
                          'filename': Path(artifact['path']).name, 'sha256': artifact['sha256'],
                          'intact': intact(store, artifact), 'revision': approval['revision'],
                          'destination': approval['destination'],
                          'channel': 'folder' if channel_for(approval['destination']) else None,
                          'approved_by': next((e['actor'] for e in snap['events']
                                               if e['kind'] == 'output.approved' and e['payload'].get('id') == approval['id']), None)}
                if delivery:
                    detail['delivery_id'] = delivery['id']
                add('authorize_delivery', approval['id'], approval['created_at'], detail)
            if task['status'] == 'approved' and delivery and delivery['status'] == 'not_sent':
                add('delivery_blocked', delivery['id'], _delivery_since(snap, delivery),
                    {'delivery_id': delivery['id'], 'approval_id': approval['id'],
                     'destination': approval['destination'], 'evidence': delivery['evidence_id']})
        for question in snap['questions']:
            if question['state'] == 'open':
                add('answer_question', question['id'], question['created_at'],
                    {k: question[k] for k in ('question', 'options', 'asked_by', 'revision')} |
                    {'task_revision': task['revision']})
        if task['owner'] == me and task['status'] == 'review' and current_artifacts:
            artifact = current_artifacts[-1]
            since = next(e['created_at'] for e in reversed(snap['events'])
                         if e['kind'] == 'run.completed' and e['payload'].get('artifact_id') == artifact['id'])
            add('review_output', artifact['id'], since,
                {'artifact_id': artifact['id'], 'run_id': artifact['run_id'],
                 'filename': Path(artifact['path']).name, 'revision': task['revision']})
        if task['owner'] == me:
            for row in snap['inputs']:
                if row['status'] == 'received':
                    add('handle_input', row['id'], row['created_at'],
                        {'input_id': row['id'], 'text': row['text'], 'submitted_by': row['submitted_by']})
        control = next((e for e in reversed(snap['events']) if e['kind'] == 'task.control'), None)
        if control and task['status'] in ('paused', 'waiting_input'):
            suppressed = task['status'] == 'waiting_input' and any(
                e['seq'] > control['seq'] and e['kind'] in ('question.asked', 'input.received') for e in snap['events'])
            if not suppressed:
                add(task['status'], control['seq'], control['created_at'], {'reason': control['payload']['reason']})
    return sorted(items, key=sort_key)


def running_runs(store) -> int:
    return store.db.execute("SELECT COUNT(*) FROM runs WHERE status='running'").fetchone()[0]


def allowed(store, task_id, *, me, busy=False) -> dict:
    result = {'answer': [], 'input': False, 'pause': False, 'resume': False, 'cancel': False,
              'take_over': False, 'hand_back': [], 'approve': [], 'authorize': None,
              'retry_delivery': [], 'reconcile_delivery': [], 'confirm_not_sent': [], 'handle_input': []}
    if busy:
        return result
    snap = store.snapshot(task_id)
    task = snap['task']
    artifacts, approvals = _current(snap)
    running = any(r['status'] == 'running' for r in snap['runs'])
    unresolved = any(d['status'] in ('sending', 'uncertain') for d in snap['deliveries'])
    active = task['status'] != 'cancelled'
    result.update(answer=[q['id'] for q in snap['questions'] if q['state'] == 'open'],
                  input=active, pause=not running and not unresolved and task['status'] not in ('cancelled', 'delivered'),
                  cancel=not running and not unresolved and task['status'] not in ('cancelled', 'delivered'),
                  resume=task['status'] == 'paused' or (task['status'] == 'waiting_input' and task['owner'] == me),
                  take_over=active and task['owner'] != me)
    if active:
        owners = []
        for event in snap['events']:
            if event['kind'] == 'task.created' and event['payload'].get('owner'):
                owners.append(event['payload']['owner'])
            elif event['kind'] == 'task.owner_changed':
                owners.extend([event['payload']['from'], event['payload']['to']])
        for owner in reversed(owners):
            if not owner.startswith('human:') and owner != task['owner'] and owner not in result['hand_back']:
                result['hand_back'].append(owner)
    if task['owner'] == me:
        if task['status'] in ('review', 'approved'):
            result['approve'] = [a['id'] for a in artifacts if intact(store, a)]
        if active:
            result['handle_input'] = [row['id'] for row in snap['inputs'] if row['status'] == 'received']
    by_artifact = {a['id']: a for a in snap['artifacts']}
    by_delivery = {d['approval_id']: d for d in snap['deliveries']}
    for approval in approvals:
        delivery = by_delivery.get(approval['id'])
        if task['status'] == 'approved' and channel_for(approval['destination']) and intact(store, by_artifact[approval['artifact_id']]):
            if delivery is None or delivery['status'] in ('queued', 'not_sent'):
                result['authorize'] = approval['id']
        if (task['status'] == 'approved' and delivery and delivery['status'] == 'not_sent'
                and intact(store, by_artifact[approval['artifact_id']])):
            result['retry_delivery'].append(delivery['id'])
    for delivery in snap['deliveries']:
        if delivery['status'] in ('sending', 'uncertain'):
            result['reconcile_delivery'].append(delivery['id'])
            result['confirm_not_sent'].append(delivery['id'])
    return result
