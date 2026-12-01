"""All r39 IDs retained; immutable oracle plus reviewed r40 semantic deltas."""
import hashlib,json,os,unittest
from pathlib import Path
from routing_probe_support import digest, observe
ROOT=Path(__file__).parent/'fixtures'
CASES=json.loads((ROOT/'r39_routing_cases.json').read_text())
EXPECTED=json.loads((ROOT/'r39_routing_expected.json').read_text())
REVIEW=json.loads((ROOT/'r40_routing_reviewed_overrides.json').read_text())
assert hashlib.sha256((ROOT/'r39_routing_expected.json').read_bytes()).hexdigest()==REVIEW['baseline_sha256']
assert sum(map(len,CASES.values()))==2454
for row in REVIEW['rows']:
    assert row['verdict']=='APPROVE_INTENDED' and row['case']==CASES[row['name']][row['index']]
    for change in row['delta']:
        target=EXPECTED[row['name']][row['index']]
        for key in change['path'][:-1]:target=target[key]
        key=change['path'][-1]
        assert target[key]==change['before'],(row['name'],row['index'],change['path'])
        target[key]=change['after']
REVIEW41=json.loads((ROOT/'r41_routing_reviewed_overrides.json').read_text())
assert hashlib.sha256((ROOT/'r40_routing_reviewed_overrides.json').read_bytes()).hexdigest()==REVIEW41['parent_overrides_sha256']
for row in REVIEW41['rows']:
    assert row['verdict']=='APPROVE_INTENDED' and row['case']==CASES[row['name']][row['index']]
    for change in row['delta']:
        target=EXPECTED[row['name']][row['index']]
        for key in change['path'][:-1]:target=target[key]
        key=change['path'][-1]
        assert target[key]==change['before'],(row['name'],row['index'],change['path'])
        target[key]=change['after']
NATIVE54=json.loads((ROOT/'native54_routing_reviewed_overrides_v1.json').read_text())
assert hashlib.sha256((ROOT/'r39_routing_expected.json').read_bytes()).hexdigest()==NATIVE54['baseline_sha256']
assert hashlib.sha256((ROOT/'r41_routing_reviewed_overrides.json').read_bytes()).hexdigest()==NATIVE54['parent_overrides_sha256']
assert NATIVE54['after_raw_state']==[[1000],False,[]]
native54_after=hashlib.sha256(json.dumps([[1000],False,[]],sort_keys=True,ensure_ascii=True,default=str).encode()).hexdigest()
native54_seen=set()
for row in NATIVE54['rows']:
    key=(row['name'],row['index'])
    assert key not in native54_seen and row['case']==CASES[row['name']][row['index']]
    native54_seen.add(key)
    assert row['verdict']=='APPROVE_NATIVE_DEFAULTS_V1'
    assert [change['path'] for change in row['delta']]==[['variables','NEXTCOM'],['variables','PREVCOM']]
    for change in row['delta']:
        assert change['after']==native54_after
        target=EXPECTED[row['name']][row['index']]['variables']
        assert target[change['path'][-1]]==change['before']
        target[change['path'][-1]]=change['after']
assert native54_seen=={(name,index) for name,entries in CASES.items() for index in range(len(entries))}
RETURNF42=json.loads((ROOT/'r42_returnf_reviewed_overrides_v1.json').read_text())
assert hashlib.sha256((ROOT/'r39_routing_expected.json').read_bytes()).hexdigest()==RETURNF42['baseline_sha256']
assert hashlib.sha256((ROOT/'native54_routing_reviewed_overrides_v1.json').read_bytes()).hexdigest()==RETURNF42['parent_overrides_sha256']
assert len(RETURNF42['rows'])==1
returnf_row=RETURNF42['rows'][0]
assert returnf_row['verdict']=='APPROVE_NATIVE_RETURNF_V1'
assert returnf_row['name']=='RETURNF' and returnf_row['index']==10
assert returnf_row['case']=={'entry':'vm','raw':'"wrong"','skip':False}
evidence_root=ROOT/'survey-method-return-native'/'FUNCTION_OPPOSITE_RETURN_STRING'
evidence=json.loads((evidence_root/'manifest.json').read_text())
assert hashlib.sha256((evidence_root/'manifest.json').read_bytes()).hexdigest()==RETURNF42['evidence_manifest_sha256']
assert evidence['case_id']=='FUNCTION_OPPOSITE_RETURN_STRING'
for item in evidence['files']:
    raw=(evidence_root/item['path']).read_bytes()
    assert len(raw)==item['bytes'] and hashlib.sha256(raw).hexdigest()==item['sha256'],item['path']
case_record=json.loads((evidence_root/'CASE.json').read_text(encoding='utf-8-sig'))
comparison=json.loads((evidence_root/'COMPARISON.json').read_text(encoding='utf-8-sig'))
assert case_record['case_id']==evidence['case_id']
assert comparison['fixture']['sha256']==evidence['fixture_sha256']
assert comparison['native']['executable_sha256']==evidence['native_executable_sha256']
assert comparison['native']['runs'][0]['log_sha256']==comparison['native']['runs'][1]['log_sha256']==evidence['native_log_sha256']
assert comparison['public_pyz']['sha256']==evidence['public_pyz_sha256']
assert any('RETURNF type mismatch' in line for line in comparison['public_pyz']['stderr_lines'])
fixture=(evidence_root/'fixture.ERB').read_text(encoding='utf-8-sig')
assert '@FINTBAD()' in fixture and '#FUNCTION\nRETURNF "wrong"' in fixture
native_log=(evidence_root/'native-01'/'emuera.log').read_bytes().decode('utf-16')
assert all(line in native_log for line in evidence['native_observed_lines'])
for change in returnf_row['delta']:
    target=EXPECTED[returnf_row['name']][returnf_row['index']]
    for key in change['path'][:-1]:target=target[key]
    key=change['path'][-1]
    assert target[key]==change['before'],(returnf_row['name'],returnf_row['index'],change['path'])
    target[key]=change['after']
# Creator.Method.cs ConvertIntMethod validates the radix before reading A++.
# The COVCONVERT02 and COVCONVERTCMD02 native logs pin the diagnostic.
for index in (0, 5, 7, 12):
    case = CASES['CONVERT'][index]
    assert case == {'entry': 'direct' if index < 7 else 'vm',
                    'raw': 'A++,RAND(10)' if index in (5, 12) else '1,1', 'skip': False}
    expected = EXPECTED['CONVERT'][index]
    assert expected['error']['message'] == 'CONVERT base must be 2,8,10,16'
    expected['error']['message'] = 'CONVERT関数の第２引数は2, 8, 10, 16のいずれかでなければなりません'
    if index in (5, 12):
        assert expected['variables']['A'] == digest([[1000], False, [([0], 7)]])
        expected['variables']['A'] = digest([[1000], False, [([0], 6)]])
# Process.ScriptProc keeps saveSkip once per process. The frozen routing
# snapshots represented it as a stack on each active frame.
for command, rows in EXPECTED.items():
    for index, expected in enumerate(rows):
        case = CASES[command][index]
        direct_guard = command in ('NOSKIP', 'ENDNOSKIP') and case['entry'] == 'direct'
        captured = direct_guard and command == 'NOSKIP'
        for frame in expected['frames']:
            assert frame.pop('skip_marks') == ([case['skip']] if captured else [])
        if direct_guard:
            expected['saved_skip_print'] = case['skip'] if captured else False
            if command == 'ENDNOSKIP':
                assert expected['error'] == {'type': 'EraError', 'code': 'E_FLOW',
                                             'message': 'ENDNOSKIP reached without active NOSKIP'}
                assert expected['result'] is None
                expected.update(error=None, result=True)
# BEGIN invokes ProcessState.Return directly. The nested TITLE fixture
# observed RESULT=77 in the caller on both v24 runs.
zero_result = digest([[1000], False, []])
initial_result = digest([[1000], False, [([0], 77)]])
assert CASES['BEGIN'][7] == {'entry': 'vm', 'raw': 'TITLE', 'skip': False}
assert EXPECTED['BEGIN'][7]['variables']['RESULT'] == zero_result
EXPECTED['BEGIN'][7]['variables']['RESULT'] = initial_result
# DOTRAIN changes SystemState and returns to the script. In the VM probe,
# the next instruction is an ordinary RETURN; the direct probe stops earlier.
for index, entry in ((16, 'direct'), (17, 'vm')):
    assert CASES['DOTRAIN'][index] == {'entry': entry, 'raw': '1', 'skip': False, 'prepared': True}
    row = EXPECTED['DOTRAIN'][index]
    assert row['error'] == {'type': 'TrainRequest', 'code': None, 'message': '1'}
    assert row['result'] is None
    row.update(error=None, result=True if entry == 'direct' else 0, pending_train_command=1)
    if entry == 'vm':
        assert row['variables']['RESULT'] == initial_result and row['steps'] == 1
        assert row['frames'] == [{'function': 'MAIN', 'pc': 1, 'loops': '{}', 'selects': '{}', 'finished': False}]
        row['variables']['RESULT'] = zero_result
        row.update(steps=2, frames=[])
# GetcharaMethod reads the character number, then returns immediately with
# SP disabled. RAND in the optional flag therefore leaves the seed untouched.
for index, control, entry in ((5, 0, 'direct'), (12, 7, 'vm')):
    assert CASES['GETCHARA'][index] == {'entry': entry, 'raw': 'A++,RAND(10)', 'skip': False}
    assert CASES['GETCHARA'][control] == {'entry': entry, 'raw': '1', 'skip': False}
    assert EXPECTED['GETCHARA'][index]['rng'] == 'e09cd9f269d1582e2a6d124486569f85fc8029c3173473693e220e836ac6d1c7'
    EXPECTED['GETCHARA'][index]['rng'] = EXPECTED['GETCHARA'][control]['rng']

# Emuera's PrintTemporaryLine calls PrintSingleLine: nonempty text commits
# one temporary history row; empty text leaves the buffer untouched. The
# C202_07/09/10 Native OUTPUTLOG replay also checks the row's later removal.
for case, expected in zip(CASES['REUSELASTLINE'], EXPECTED['REUSELASTLINE'], strict=True):
    if case['entry'] != 'vm' or case['skip']:
        continue
    prefix = 'first\nsecond\n'
    assert expected['output'].startswith(prefix) and expected['history'] == ['first', 'second']
    assert expected['stderr'] == (
        '[PyEmuera warning] Redirected output cannot erase earlier bytes; '
        'REUSELASTLINE replaces only pending VM text.\n'
    )
    temporary_text = expected['output'].removeprefix(prefix)
    if temporary_text:
        expected['history'].append(temporary_text)
        expected['output'] += '\n'
    expected['stderr'] = ''

# Keep the historical values and side effects pinned for the absent test
# family. Only the warning depends on Windows font lookup availability.
old_font_warning = '[PyEmuera warning] CLI cannot select game fonts; CHKFONT returns 0.\n'
new_font_warning = ('[PyEmuera warning] Windows font-family queries are unavailable on this '
                    'platform; CHKFONT returns 0.\n')
font_warning_cases = 0
for expected in EXPECTED['CHKFONT']:
    if expected['stderr'] == old_font_warning:
        expected['stderr'] = '' if os.name == 'nt' else new_font_warning
        font_warning_cases += 1
assert font_warning_cases == 2

# v24 Process.ScriptProc.cs calls NewLine after printing these character tables.
# EmueraConsole.Print.cs:461,494 inserts U+0020 when the forced buffer is empty.
for command in ('PRINT_EXP', 'PRINT_MARK', 'PRINT_TALENT'):
    for index, entry in enumerate(('direct', 'vm'), 16):
        assert CASES[command][index] == {'entry': entry, 'raw': '0', 'skip': False, 'prepared': True}
        expected = EXPECTED[command][index]
        assert expected['output'] == 'first\nsecond\n\n'
        expected['output'] = 'first\nsecond\n \n'

class RoutingContracts(unittest.TestCase):
    pass
for name,cases in CASES.items():
    def test(self,name=name,cases=cases):
        for i,case in enumerate(cases):
            with self.subTest(case=case):self.assertEqual(observe(name,case),EXPECTED[name][i])
    setattr(RoutingContracts,'test_'+name,test)
