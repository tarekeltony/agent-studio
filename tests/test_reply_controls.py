import time

from test_studio import H, c, calls_for, create, events
from test_stop_steer import until
from test_v2 import wait_any


def session(sid):
    return c.get(f'/api/sessions/{sid}', headers=H).json()


def test_stop_one_reply_leaves_another_running():
    sid = create(mode='team', coordinator='claude', request='Develop a plan [fixture:slow-codex] [fixture:slow-agy]')
    s = until(lambda: (lambda x: x if len([t for t in x['tasks'] if t['status'] == 'running' and t['agent'] in ('codex', 'agy')]) == 2 else None)(session(sid)), timeout=25)
    tasks = {t['agent']: t for t in s['tasks'] if t['status'] == 'running'}
    response = c.post(f"/api/sessions/{sid}/tasks/{tasks['codex']['id']}/stop", headers=H)
    assert response.status_code == 200, response.text
    until(lambda: next(t for t in session(sid)['tasks'] if t['id'] == tasks['codex']['id'])['status'] == 'cancelled')
    s = wait_any(sid)
    assert next(t for t in s['tasks'] if t['id'] == tasks['agy']['id'])['status'] == 'completed'
    assert s['status'] != 'cancelled'


def test_retry_one_completed_reply_keeps_exact_brief_and_links_card():
    sid = create(mode='direct', coordinator='claude', request='Write a short answer')
    s = wait_any(sid)
    first = s['tasks'][0]
    original = next(b for _, tid, b in calls_for(sid) if tid == first['id'])
    r = c.post(f"/api/sessions/{sid}/tasks/{first['id']}/retry-reply", headers=H)
    assert r.status_code == 200, r.text
    ev = until(lambda: next((e for e in events(sid) if e['type'] == 'assignment.dispatched' and e['meta'].get('retry_of') == first['id']), None))
    retry = until(lambda: next((t for t in session(sid)['tasks'] if t['id'] == ev['task_id'] and t['status'] == 'completed'), None))
    assert retry['agent'] == first['agent']
    again = next(b for _, tid, b in calls_for(sid) if tid == retry['id'])
    # 09-Nov: the original assignment is kept exactly; the current task state is added after it (Tarek may have corrected
    # something since), and both revisions are recorded on the dispatch
    assert {k: v for k, v in again.items() if k != 'objective'} == {k: v for k, v in original.items() if k != 'objective'}
    assert again['objective'].startswith(original['objective']) and '## Task state now' in again['objective']
    assert ev['meta']['retry_state_rev'] is not None and 'state_rev' in ev['meta']
    assert len(session(sid)['tasks']) == len(s['tasks']) + 1
