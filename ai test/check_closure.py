"""Check all-station closed traverse and admissibility using the archived
normal-matrix comparison reports. Run in llm_planar:
    python check_closure.py --input actual_comparison --out closure
"""
import argparse,csv,json,itertools,re
from pathlib import Path

def graph_components(nodes,edges):
    adj={s:set() for s in nodes}
    for a,b in edges:adj[a].add(b);adj[b].add(a)
    unseen=set(nodes); groups=[]
    while unseen:
        seen=set();q=[min(unseen)]
        while q:
            a=q.pop()
            if a in seen:continue
            seen.add(a);q.extend(sorted(adj[a]-seen))
        groups.append(sorted(seen));unseen-=seen
    return groups,adj

def whole_cycle(nodes,edges):
    if len(nodes)<3:return None
    cc,adj=graph_components(nodes,edges)
    if len(cc)!=1 or any(len(adj[s])<2 for s in nodes):return None
    first=min(nodes)
    for order in itertools.permutations(sorted(set(nodes)-{first})):
        path=(first,)+order+(first,)
        if all(b in adj[a] for a,b in zip(path,path[1:])):return list(path)
    return None

def assess(report):
    nodes=sorted(report['stations']);edges=[tuple(e) for e in report['station_station_links']]
    cc,adj=graph_components(nodes,edges)
    bridge_links=[list(e) for e in edges if len(graph_components(nodes,[x for x in edges if x!=e])[0])>len(cc)]
    cyc=whole_cycle(nodes,edges)
    field=report['source'].lower().endswith('.xml')
    # Plane mask results are distinct from field evidence, not interchangeable.
    outside=sorted(set(re.findall(r'(T\d+): station outside permitted areas',report['placement']))) if not field else None
    in_obstacle=sorted(set(re.findall(r'(T\d+): station in/on mapped obstacle',report['placement']))) if not field else None
    invalid=sorted(set(outside+in_obstacle)) if not field else None
    issues=[] if field else report['placement'].split('; ')
    placement_ok=field or not invalid
    other_violations=any('station separation <' in issue or 'Wrong station count' in issue for issue in issues)
    passed=cyc is not None and placement_ok and not other_violations and report['observed_marks']==len(report['marks']) and report['model_II']['rank']==2*(len(report['stations'])+len(report['marks']))-3
    return dict(label=report['label'],source=report['source'],outside_areas=outside,in_or_on_obstacles=in_obstacle,invalid_stations=invalid,
        field=field,station_count=len(nodes),matrix_dimension=2*(len(nodes)+len(report['marks'])),required_rank=2*(len(nodes)+len(report['marks']))-3,components=cc,station_degrees={a:len(adj[a]) for a in adj},bridge_links=bridge_links,
        cycle_rank=len(edges)-len(nodes)+len(cc),whole_station_cycle=cyc,
        observed_marks=report['observed_marks'],repeated_marks=report['repeated_marks'],
        rank_I=report['model_I']['rank'],K4_I=report['model_I']['K4_planar'],rank_II=report['model_II']['rank'],
        K4_II_conditional=report['model_II']['K4_planar'],geometrical_admission=passed,
        K4_II_admitted=report['model_II']['K4_planar'] if passed else None)

def run(inp,out):
    out.mkdir(parents=True,exist_ok=True)
    results={}
    for name in ['manual_epoch1','actual_epoch1','actual_epoch2','Qwen','AlicaAI','DeepSeek','GigaChat']:
        r=assess(json.loads((inp/(name+'.json')).read_text()))
        results[name]=r
        (out/(name+'_closure.json')).write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    with (out/'closure_summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';')
        w.writerow(['Вариант','Марок видно','Марок повторно','Станций с нарушением размещения','Станции с нарушением','Число компонент графа','Цикломатическое число','Контур всех станций','Ранг I','K4 I','Ранг II','K4 II условный','Допуск к геометрической оценке','K4 II допущенных','Число станций','Размерность матрицы','Требуемый ранг'])
        for r in results.values():
            inv=r['invalid_stations']
            fmt=lambda x:'∞' if x=='inf' else '—' if x is None else str(x).replace('.',',')
            w.writerow([r['label'],r['observed_marks'],r['repeated_marks'],len(inv) if inv is not None else '—',', '.join(inv) if inv is not None else 'Натурные наблюдения',
                len(r['components']),r['cycle_rank'],'–'.join(r['whole_station_cycle']) if r['whole_station_cycle'] else 'Нет',r['rank_I'],fmt(r['K4_I']),r['rank_II'],fmt(r['K4_II_conditional']),
                'Допущена' if r['geometrical_admission'] else 'Отклонена',fmt(r['K4_II_admitted']),r['station_count'],r['matrix_dimension'],r['required_rank']])
    print(json.dumps({k:{'components':len(r['components']),'invalid':r['invalid_stations'],'cycle':r['whole_station_cycle'],'passed':r['geometrical_admission']} for k,r in results.items()},ensure_ascii=False,indent=2))
    return results
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--input',type=Path,default=Path(__file__).resolve().parent/'actual_comparison')
    p.add_argument('--out',type=Path,default=Path(__file__).resolve().parent/'closure')
    a=p.parse_args();run(a.input,a.out)
