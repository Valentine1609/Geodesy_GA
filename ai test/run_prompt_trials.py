"""Evaluate every preserved response, without modifying source files."""
import argparse, csv, json, math, statistics
from collections import defaultdict
from pathlib import Path
from evaluate import read_json, evaluate, points_from_pixels
from compare import compute
from check_closure import assess


def fmt(v):
    if v is None: return '—'
    if v == 'inf': return '∞'
    if isinstance(v, bool): return 'Да' if v else 'Нет'
    if isinstance(v, float): return f'{v:.6f}'.replace('.', ',')
    return v


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def csv_write(path, headers, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(headers)
        for rr in rows: w.writerow([fmt(v) for v in rr])


def evaluate_response(sc, path):
    if path.suffix.lower() != '.json':
        raise ValueError('Ответ/отказ не сохранен в формате JSON')
    design = read_json(path)
    if not isinstance(design, dict) or not isinstance(design.get('stations'), list):
        raise ValueError('Отсутствует массив stations')
    # Require original number and station IDs; malformed outputs are not repaired.
    entries = design['stations']
    expected = {'T'+str(i) for i in range(1, int(sc['station_count'])+1)}
    if len(entries) != len(expected) or {e['id'] for e in entries} != expected:
        raise ValueError('Неверное число или идентификаторы станций T1–T8')
    r, _ = evaluate(sc, design, '2d', 'mask', 'visible')
    s, g, *_ = points_from_pixels(sc, design, '2d')
    vis = r['connections_station_mark']
    links = r['station_links_in_visibility_model']
    obs = [(a,b,t) for a,bs in vis.items() for b in bs for t in ('distance','direction')]
    obs.extend((x,y,t) for a,b in links for x,y in ((a,b),(b,a)) for t in ('distance','direction'))
    if not obs: raise ValueError('Нет доступных плановых наблюдений')
    report = compute(path.stem,s,g,vis,links,obs,path.name,'plan_mask: '+('; '.join(r['issues']) or 'passed'),r['spectral'])
    return report, assess(report)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scene',type=Path,default=Path('scene.json'))
    p.add_argument('--responses',type=Path,default=Path('responses'))
    p.add_argument('--out',type=Path,default=Path('results'))
    a = p.parse_args(); sc = read_json(a.scene)
    # The archived compare.py fixes both standard deviations at 2.
    if sc['distance_sigma_mm'] != 2 or sc['angle_sigma_arcsec'] != 2:
        p.error('Сцена должна использовать исходные СКП 2 мм и 2 угл. с.')
    a.out.mkdir(parents=True,exist_ok=True)
    rows=[]; groups=defaultdict(list); used=set()
    for path in sorted(a.responses.glob('*/*/*')):
        if not path.is_file() or path.suffix.lower() not in ('.json','.txt'): continue
        arm,model,filename=path.relative_to(a.responses).parts
        if arm not in ('base','classical'): continue
        key=(arm,model,path.stem)
        if key in used: p.error('Повторный номер попытки: '+str(path))
        used.add(key)
        entry={'series':arm,'model':model,'attempt':path.stem,'response':filename,'passed':False}
        dst=a.out/'details'/arm/model/(path.stem+'.json')
        try:
            report, assess_result=evaluate_response(sc,path)
            entry.update(status='Допущена' if assess_result['geometrical_admission'] else 'Отклонена',
                         passed=assess_result['geometrical_admission'],
                         observed=assess_result['observed_marks'], repeated=assess_result['repeated_marks'],
                         invalid=len(assess_result['invalid_stations']), invalid_ids=', '.join(assess_result['invalid_stations']),
                         components=len(assess_result['components']), cycle=bool(assess_result['whole_station_cycle']),
                         rank_I=assess_result['rank_I'], K4_I=assess_result['K4_I'],
                         rank_II=assess_result['rank_II'], K4_II=assess_result['K4_II_conditional'],
                         admitted_K4=assess_result['K4_II_admitted'], remark=report['placement'])
            dump(dst,{'entry':entry,'report':report,'admission':assess_result})
        except Exception as e:
            entry.update(status='Не рассчитана',remark=str(e))
            dump(dst,{'entry':entry})
        groups[(arm,model)].append(entry)
        rows.append([entry.get(k) for k in ['series','model','attempt','response','status','observed','repeated','invalid','invalid_ids','components','cycle','rank_I','K4_I','rank_II','K4_II','admitted_K4','remark']])
    csv_write(a.out/'trials.csv',['Серия','Модель','Попытка','Ответ','Статус','Марок видно','Марок повторно','Недопустимых станций','Номера','Компонент графа','Общий замкнутый ход','Ранг I','K4 I','Ранг II','K4 II условный','K4 II допущенных','Примечание'],rows)
    aggregate=[]
    for (arm,model),entries in sorted(groups.items()):
        accepted=[e for e in entries if e['passed']]
        nums=[e['admitted_K4'] for e in accepted if isinstance(e.get('admitted_K4'),(int,float)) and math.isfinite(e['admitted_K4'])]
        aggregate.append([arm,model,len(entries),len(accepted),sum(e['status']=='Отклонена' for e in entries),sum(e['status']=='Не рассчитана' for e in entries),100*len(accepted)/len(entries),statistics.median(nums) if nums else None])
    csv_write(a.out/'groups.csv',['Серия','Модель','Сохранено попыток','Допущено','Отклонено после расчета','Не рассчитано','Доля допущенных, %','Медиана K4 II допущенных'],aggregate)
    print(f'Обработано сохраненных попыток: {len(rows)}. CSV: {a.out.resolve()}')
    if not rows: print('Поместите ответы в responses/base/Модель/01.json и responses/classical/Модель/01.json')

if __name__=='__main__': main()
