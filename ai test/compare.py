"""Reproduce planimetric spectral comparison with the actual field network.
Run from the archive's llm_planar: python compare.py --out actual_comparison
Raw field inputs are in ../data. NumPy is the sole external dependency.
"""
from pathlib import Path
import argparse,csv,itertools,json,xml.etree.ElementTree as ET
import numpy as np
from evaluate import read_json,evaluate,points_from_pixels,normal_matrix,spectrum
ROOT=Path(__file__).resolve().parent

def field_input(path, journal_path=None, journal_sheet=None):
    ns={'g':'http://www.gnu.org/software/gama/gama-local'}
    root=ET.parse(path).getroot()
    # Free-network spectral diagnostic: include coordinates of all points
    # regardless of GNU Gama fix/adj flags. Use the XML coordinates verbatim.
    missing={}
    if journal_path is not None:
        import openpyxl
        book=openpyxl.load_workbook(journal_path,read_only=True,data_only=True)
        for row in list(book[journal_sheet].values)[1:]:
            if not row[0]:continue
            name=str(row[0]);p=np.array([float(row[1]),float(row[2])])
            if name in missing:assert np.array_equal(missing[name],p),name
            missing[name]=p
        book.close()
    pts={}
    for p in root.findall('.//g:point',ns):
        name=p.get('id')
        if p.get('x') is not None and p.get('y') is not None:
            pts[name]=np.array([float(p.get('x')),float(p.get('y'))])
        else:
            if name not in missing:raise ValueError('Missing planimetric coordinates: '+name)
            pts[name]=missing[name]
    obs=[(o.get('from'),r.get('to'),r.tag.rsplit('}',1)[-1]) for o in root.findall('.//g:obs',ns) for r in o]
    assert all(t in ('direction','distance') for _,_,t in obs)
    assert all(float(r.get('stdev'))==2 for o in root.findall('.//g:obs',ns) for r in o)
    s={k:p for k,p in pts.items() if k.startswith('T')}
    g={k:p for k,p in pts.items() if k.startswith('G')}
    vis={k:[] for k in s}
    for a,b,t in obs:
        if t=='direction' and b in g and b not in vis[a]:vis[a].append(b)
    links=sorted(set(tuple(sorted([a,b])) for a,b,t in obs if t=='distance' and a in s and b in s))
    return s,g,vis,links,obs

def reduced_direction_matrix(s,g,obs,dist_sigma=2.,ang_sigma=2.):
    # Direct distance and direction observations; independent orientation
    # parameter at each instrument setup. Eliminate orientations via centering
    # the whitened directional Jacobian rows within each station (Schur complement).
    pts={**s,**g};ix={k:slice(2*i,2*i+2) for i,k in enumerate(pts)}
    n=2*len(pts);direction_rows={k:[] for k in s};rows=[]
    wd=1/(dist_sigma/1000);wa=1/np.deg2rad(ang_sigma/3600)
    for a,b,t in obs:
        d=pts[b]-pts[a];r2=d@d
        if r2<=1e-12:raise ValueError('Coincident points')
        row=np.zeros(n)
        if t=='distance':grad=d/np.sqrt(r2);w=wd
        elif t=='direction':grad=np.array([d[1],-d[0]])/r2;w=wa
        else:raise ValueError(t)
        row[ix[a]]=-grad*w;row[ix[b]]=grad*w
        if t=='direction':direction_rows[a].append(row)
        else:rows.append(row)
    for a,rr in direction_rows.items():
        if rr:
            B=np.array(rr);rows.extend(B-B.mean(axis=0))
    A=np.array(rows);return A.T@A

def connected(ids,links):
    v=set();stack=[next(iter(ids))]
    while stack:
        a=stack.pop()
        if a in v:continue
        v.add(a)
        for b,c in links:
            if a==b:stack.append(c)
            elif a==c:stack.append(b)
    return len(v)==len(ids)

def compute(label,s,g,vis,links,obs,source,placement,model1_expected=None):
    N1,o=normal_matrix(s,g,vis,2,2,'2d',links)
    N2=reduced_direction_matrix(s,g,obs)
    sp1=spectrum(N1,'2d');sp2=spectrum(N2,'2d')
    if model1_expected:
        assert sp1['rank']==model1_expected['rank']
        assert sp1['K4_planar']==model1_expected['K4_planar'] or np.isclose(sp1['K4_planar'],model1_expected['K4_planar'])
    counts={k:sum(k in ids for ids in vis.values()) for k in g}
    return dict(label=label,source=source,placement=placement,stations={k:p.tolist() for k,p in s.items()},marks={k:p.tolist() for k,p in g.items()},
        observed_marks=sum(n>0 for n in counts.values()),repeated_marks=sum(n>=2 for n in counts.values()),connected=connected(s,links),coverage=counts,
        station_mark_links=vis,station_station_links=links,model_I_observations=o,model_II_observations=obs,
        model_I=sp1,model_II=sp2,model_II_observation_count=len(obs),N1=N1.tolist(),N2=N2.tolist())

def run(scene_path,responses,field_paths,out,manual_path=None,journal_path=None):
    sc=read_json(scene_path);out.mkdir(parents=True,exist_ok=True);results=[]
    assert sc['distance_sigma_mm']==sc['angle_sigma_arcsec']==2
    for label,f in [('Qwen','Qwen.json'),('Алиса AI','AlicaAI.json'),('DeepSeek','DeepSeek.json'),('GigaChat','GigaChat.json')]:
        design=read_json(responses/f);r,_=evaluate(sc,design,'2d','mask','visible');s,g,*_=points_from_pixels(sc,design,'2d')
        vis=r['connections_station_mark'];links=r['station_links_in_visibility_model']
        # For a proposed layout the observations are potential, not field data.
        obs=[(a,b,t) for a,bs in vis.items() for b in bs for t in ('distance','direction')]
        obs.extend((x,y,t) for a,b in links for x,y in ((a,b),(b,a)) for t in ('distance','direction'))
        results.append(compute(label,s,g,vis,links,obs,f, 'plan_mask: '+('; '.join(r['issues']) or 'passed'),r['spectral']))
    for i,path in enumerate(field_paths,1):
        s,g,vis,links,obs=field_input(path)
        results.append(compute(f'Автоматизированная, эпоха {i}',s,g,vis,links,obs,path.name,'Реализована на местности; по маске снимка не проверялась'))
    keys=['Qwen','AlicaAI','DeepSeek','GigaChat','actual_epoch1','actual_epoch2']
    if manual_path is not None:
        s,g,vis,links,obs=field_input(manual_path,journal_path,'hod1_1')
        r=compute('Ручная, эпоха 1',s,g,vis,links,obs,manual_path.name,'Реализована на местности; по маске снимка не проверялась')
        r['coordinate_sources']={'stations':manual_path.name,'marks':'field_journals.xlsx, hod1_1'}
        results.append(r);keys.append('manual_epoch1')
    for k,r in zip(keys,results):
        (out/(k+'.json')).write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    def fmt(v):
        return '∞' if v=='inf' else f'{v:.6f}'.replace('.',',')
    with (out/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';');w.writerow(['Вариант','Марок видно','Марок с двух и более станций','Связный граф станций','Число уравнений I','Ранг I','K4 I','Доп. дефект I','Число наблюдений II','Ранг II','K4 II','Доп. дефект II','Источник','Проверка размещения','Число станций','Размерность матрицы','Требуемый ранг'])
        for r in results:
            i,j=r['model_I'],r['model_II']
            w.writerow([r['label'],r['observed_marks'],r['repeated_marks'],'Да' if r['connected'] else 'Нет',sum(r['model_I_observations'].values()),i['rank'],fmt(i['K4_planar']),i['nullity']-3,r['model_II_observation_count'],j['rank'],fmt(j['K4_planar']),j['nullity']-3,r['source'],r['placement'],len(r['stations']),i['matrix_dimension'],i['matrix_dimension']-3])
    return results

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--scene',type=Path,default=ROOT/'scene.json');p.add_argument('--responses',type=Path,default=ROOT/'responses')
    p.add_argument('--field1',type=Path,default=ROOT.parent/'data'/'ZHA1_.xml');p.add_argument('--field2',type=Path,default=ROOT.parent/'data'/'ZHA2.xml')
    p.add_argument('--manual',type=Path,default=ROOT.parent/'data'/'hod1_1.xml');p.add_argument('--journal',type=Path,default=ROOT.parent/'data'/'field_journals.xlsx');p.add_argument('--out',type=Path,default=ROOT/'actual_comparison');a=p.parse_args()
    rr=run(a.scene,a.responses,[a.field1,a.field2],a.out,a.manual,a.journal)
    for r in rr:print(r['label'],r['model_I']['rank'],r['model_I']['K4_planar'],r['model_II']['rank'],r['model_II']['K4_planar'])
