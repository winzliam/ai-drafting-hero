"""Checks the rules around the language model with a fake model: no key, no internet.   python app/rag/test_ask.py"""
import io
import json
import os
import sys
import tempfile
import urllib.error
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ask  # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
bad, calls, reply = 0, [], ['']


def check(ok, name):
    global bad
    bad += not ok
    print('ok  ' if ok else 'FAIL', name)


def fake(prompt, model=None):
    calls.append(prompt)
    return reply[0]


ask.VECTORS = Path(tempfile.mkdtemp()) / 'v.npz'
real_generate, ask.generate = ask.generate, fake
A = ask.Ask()


def run(q, text=''):
    calls.clear()
    reply[0] = text
    return A.ask(q)


r = run('ทำไมคนชอบแบน Rouie', 'Rouie ถูกแบน 94% ในแพตช์ล่าสุด [1]')
check(r['status'] == 'ok' and r['sources'][0]['title'] == 'สถิติ Rouie', 'good answer keeps its source')
check('94%' in calls[0] and len(calls[0]) < 6000, f'only the found documents are sent ({len(calls[0])} characters)')
check(run('ทำไมคนชอบแบน Rouie', 'Rouie ถูกแบน 99.5% [1]')['status'] == 'unchecked', 'invented number is rejected')
check(run('คู่หูของ Hayate มีใครบ้าง', 'Yena (ชนะ 71% จาก 28 เกม), Zuka (ชนะ 69% จาก 16 เกม) [1]')['status'] == 'ok', 'numbers of the right heroes pass')
check(run('คู่หูของ Hayate มีใครบ้าง', 'Yena (ชนะ 69% จาก 16 เกม), Zuka (ชนะ 71% จาก 28 เกม) [1]')['status'] == 'unchecked', 'numbers swapped between heroes are rejected')
check(run('อยากได้โรมที่ดึงศัตรูได้', "มี 5 ตัว: Enzo, Grakk, Krizzix, Toro, Y'bneth [1]")['status'] == 'ok', 'a correct count of the named heroes passes')
check(run('อยากได้โรมที่ดึงศัตรูได้', 'มี 7 ตัว: Enzo, Grakk [1]')['status'] == 'unchecked' and len(calls) == 2, 'a wrong count is rejected after one retry')
check(run('ตัวไหนมีฮีลบ้าง', 'เช่น Allain, Evita [1]')['status'] == 'unchecked', 'a hero that is not in the data is rejected')
check(run('ทำไมคนชอบแบน Rouie', 'Rouie ถูกแบน 94% [9]')['status'] == 'unchecked', 'invented source is rejected')
check(run('ทำไมคนชอบแบน Rouie', 'Rouie เก่งมาก')['status'] == 'unchecked', 'answer without a source is rejected')
check(run('Rouie ราคากี่คอยน์', 'NO_DATA')['status'] == 'no_data', 'model may say there is no data')
r = run('วันนี้อากาศเป็นยังไง')
check(r['status'] == 'no_data' and not calls, 'off-topic: model not called')
r = run('teemi เล่นเลนไหน')
check(r['status'] == 'ask_back' and 'Teemee' in r['answer'] and 'Teeri' in r['answer'] and not calls, 'unclear name: asks back, model not called')
r = A.ask('teemi เล่นเลนไหน', meant='Teemee')
check(r['status'] != 'ask_back' and r['understood']['heroes'] == ['Teemee'] and not r['answer'].startswith('(เข้าใจ'), 'the name chosen after asking back is used')
r = run('zil เล่นเลนไหน')
check(r['status'] == 'ask_back' and r['options'] == ['Zill'] and not calls, 'short misspelled name: offers the closest hero, model not called')
r = A.ask('zil เล่นเลนไหน', meant='Zill')
check(r['understood']['heroes'] == ['Zill'], 'the offered name can be chosen')
check(run('ไปกินข้าวที่ไหนดี')['status'] != 'ask_back', 'ordinary sentence: no hero offered')
check(run('teeme เล่นเลนไหน', 'Teemee เล่นโรม [1]')['answer'].startswith('(เข้าใจว่าหมายถึง Teemee)'), 'guessed name is shown')
run('Rouie ' + 'ก' * 5000, 'x')
check(len(calls[0].split('คำถาม\n')[1]) <= ask.MAX_QUESTION, 'long question is cut')

# requests: key only in the header, errors never show it
os.environ['GEMINI_API_KEY'] = 'test-key-123'
seen = {}


def fake_open(req, timeout):
    seen.update(url=req.full_url, head=dict(req.header_items()), body=json.loads(req.data))
    if seen.get('fail'):
        raise urllib.error.HTTPError(req.full_url, seen['fail'], 'x', {}, io.BytesIO(json.dumps({'error': {'message': 'bad test-key-123'}}).encode()))
    if 'Embed' in req.full_url:
        return io.BytesIO(json.dumps({'embeddings': [{'values': [1.0 + i, 2, 3]} for i in range(len(seen['body']['requests']))]}).encode())
    return io.BytesIO(json.dumps({'status': 'completed', 'steps': [{'type': 'thought', 'content': [{'type': 'text', 'text': 'hidden'}]},
                      {'type': 'model_output', 'content': [{'type': 'text', 'text': 'สวัสดี'}]}]}).encode())


ask.urllib.request.urlopen = fake_open
check(real_generate('x') == 'สวัสดี', 'answer text read from the reply, thoughts left out')
check('test-key' not in seen['url'] + json.dumps(seen['body']) and 'test-key-123' in seen['head'].values(), 'key only in the header')
err = sys.stderr
for code in (429, 401, 500):
    seen['fail'] = code
    sys.stderr = io.StringIO()
    try:
        real_generate('x')
        msg = ''
    except ask.AskError as e:
        msg = str(e)
    log, sys.stderr = sys.stderr.getvalue(), err
    check(bool(msg) and 'test-key' not in msg + log, f'error {code}: clear message, key hidden')
seen['fail'] = None
A.build_vectors(batch=300)
B = ask.Ask()
check(B.vec is not None and B.vec.shape[0] == len(B.docs) and np.allclose(np.linalg.norm(B.vec, axis=1), 1), 'vectors saved, loaded again and normalised')
print('ALL PASSED' if not bad else f'{bad} FAILED')
sys.exit(bool(bad))
