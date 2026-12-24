"""Offline experimental network evaluator for GeodeticNetworkGenerator.cs.

The original 3D matrix is evaluated using externally supplied or simplified
planar visibility.  It does not implement Unity Physics.  The separate planar
matrix is derived by omitting all vertical unknowns and elevation differences.
"""
import argparse
import itertools
import json
import math
from pathlib import Path

import numpy as np

EPS = 1e-9


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def positive(v, name):
    try:
        x = float(v)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{name}: must be supplied as a finite positive number") from e
    if not math.isfinite(x) or x <= 0:
        raise ValueError(f"{name}: must be finite and positive")
    return x


def finite_vector(value, count, label):
    x = np.asarray(value, dtype=float)
    if x.shape != (count,) or not np.all(np.isfinite(x)):
        raise ValueError(f"{label}: expected {count} finite numbers")
    return x


def point_to_xz(pixel, origin, scale, size):
    p = finite_vector(pixel, 2, "pixel")
    if size is not None and (np.any(p < 0) or np.any(p >= size)):
        raise ValueError(f"Point outside image: {p.tolist()}")
    return (p - origin) * np.array([scale, -scale])


def points_from_pixels(scene, design, mode):
    scale = positive(scene["metres_per_pixel"], "metres_per_pixel")
    size = scene.get("image_size_px")
    size = finite_vector(size, 2, "image_size_px") if size is not None else None
    origin = finite_vector(scene.get("origin_px", [0, 0]), 2, "origin_px")
    def collect(records, is_station):
        out = {}
        for rec in records:
            name = str(rec["id"])
            if name in out:
                raise ValueError(f"Duplicate id: {name}")
            x, z = point_to_xz(rec["pixel"], origin, scale, size)
            if mode == "2d":
                out[name] = np.array([x, z])
            else:
                # The same height convention must be used for all methods.
                if is_station and "verified_y_m" in rec:
                    # Assigned by the independent evaluator after model output.
                    y = rec["verified_y_m"]
                elif is_station and "default_station_y_m" in scene:
                    y = scene["default_station_y_m"]
                elif not is_station:
                    y = rec.get("y_m")
                else:
                    y = None
                if y is None or not math.isfinite(float(y)):
                    raise ValueError(f"{name}: 3d mode requires independently assigned y_m")
                out[name] = np.array([x, float(y), z])
        return out
    stations = collect(design["stations"], True)
    marks = collect(scene["marks"], False)
    if len(stations) < 2 or not marks:
        raise ValueError("At least two stations and one mark required")
    if set(stations) & set(marks):
        raise ValueError("Station and mark IDs overlap")
    if mode == "3d" and not scene.get("height_basis"):
        raise ValueError("3d mode requires documented height_basis")
    polygons = [[point_to_xz(p, origin, scale, size)
                 for p in poly] for poly in scene.get("obstacle_polygons_px", [])]
    if not all(len(poly) >= 3 for poly in polygons):
        raise ValueError("Each obstacle polygon needs at least three vertices")
    allowed = [[point_to_xz(p, origin, scale, size)
                for p in poly] for poly in scene.get("allowed_polygons_px", [])]
    if not all(len(poly) >= 3 for poly in allowed):
        raise ValueError("Each allowed polygon needs at least three vertices")
    return stations, marks, polygons, allowed


def cross(a, b):
    return float(a[0]*b[1] - a[1]*b[0])


def on_segment(a, b, p):
    return (abs(cross(b-a, p-a)) <= EPS
            and np.all(p >= np.minimum(a, b)-EPS)
            and np.all(p <= np.maximum(a, b)+EPS))


def intersects(a, b, c, d):
    ab, cd = b-a, d-c
    o1, o2 = cross(ab, c-a), cross(ab, d-a)
    o3, o4 = cross(cd, a-c), cross(cd, b-c)
    if ((o1 > EPS and o2 < -EPS or o1 < -EPS and o2 > EPS)
        and (o3 > EPS and o4 < -EPS or o3 < -EPS and o4 > EPS)):
        return True
    return any((on_segment(a,b,c), on_segment(a,b,d),
                on_segment(c,d,a), on_segment(c,d,b)))


def inside_or_boundary(p, poly):
    inside = False
    for a,b in zip(poly, poly[1:]+poly[:1]):
        if on_segment(a,b,p):
            return True
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = (b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]
            if p[0] < x:
                inside = not inside
    return inside


def plan(a, mode):
    return a if mode == "2d" else a[[0,2]]


def clear_plan(a, b, polygons, start_tol=0.2, end_tol=0.35):
    """2D screening with obstacle polygons treated as vertically unbounded.
    Trimming by source LOS tolerances is an approximation, not a 3D raycast.
    """
    distance = np.linalg.norm(b-a)
    if distance < 1e-8:
        return False
    direction = (b-a)/distance
    if distance <= start_tol+end_tol:
        # No interior to screen; a station on an obstacle is separately invalid.
        return True
    a, b = a + direction*start_tol, b-direction*end_tol
    for poly in polygons:
        if inside_or_boundary(a, poly) or inside_or_boundary(b, poly):
            return False
        if any(intersects(a,b,c,d) for c,d in zip(poly,poly[1:]+poly[:1])):
            return False
    return True


def make_connections(scene, design, stations, marks, obstacles, allowed, mode,
                     visibility_basis="mask"):
    issues = []
    for name,a in stations.items():
        p = plan(a,mode)
        if any(inside_or_boundary(p,poly) for poly in obstacles):
            issues.append(f"{name}: station in/on mapped obstacle")
        if allowed and not any(inside_or_boundary(p,poly) for poly in allowed):
            issues.append(f"{name}: station outside permitted areas")
    expected = scene.get("station_count")
    if expected is not None and len(stations) != int(expected):
        issues.append(f"Wrong station count: {len(stations)} vs {expected}")
    min_sep = positive(scene.get("min_station_separation_m", 8), "min_station_separation_m")
    for (a,p),(b,q) in itertools.combinations(stations.items(),2):
        if np.linalg.norm(q-p) < min_sep:
            issues.append(f"{a}-{b}: station separation < {min_sep} m")
    vis = {s: [] for s in stations}
    known = design.get("verified_station_mark_links") if visibility_basis == "verified" else None
    if visibility_basis == "verified":
        if not isinstance(known,dict) or set(known)!=set(stations):
            raise ValueError("verified_station_mark_links must include every selected station")
        for s,ids in known.items():
            if not isinstance(ids,list) or len(set(ids))!=len(ids) or not set(ids)<=set(marks):
                raise ValueError(f"{s}: invalid verified links")
            vis[s]=list(ids)
    else:
        lim = positive(scene.get("max_target_distance_m", 80), "max_target_distance_m")
        angle = positive(scene.get("max_vertical_angle_deg",60),"max_vertical_angle_deg")
        if angle>90:
            raise ValueError("max_vertical_angle_deg must be <=90")
        for s,a in stations.items():
            for g,b in marks.items():
                # Source's visibility offsets; matrix derivatives use unshifted points.
                diff = b-a
                if mode=="3d":
                    diff=diff.copy();diff[1] += 0.5-1.7
                    h = np.linalg.norm(diff[[0,2]])
                    if h>0 and math.degrees(math.atan2(abs(diff[1]),h))>angle:
                        continue
                if np.linalg.norm(diff)>lim:
                    continue
                if clear_plan(plan(a,mode),plan(b,mode),obstacles):
                    vis[s].append(g)
    actual_links=[]
    slimit=positive(scene.get("max_station_link_m",100),"max_station_link_m")
    for (s,a),(t,b) in itertools.combinations(stations.items(),2):
        if np.linalg.norm(b-a)<=slimit and clear_plan(plan(a,mode),plan(b,mode),obstacles):
            actual_links.append((s,t))
    if visibility_basis=="verified":
        source=design.get("verified_station_station_links")
        if not isinstance(source,list):
            raise ValueError("verified_station_station_links required for verified mode")
        actual_links=[]
        for s,t in source:
            if s not in stations or t not in stations or s==t:
                raise ValueError("Invalid verified station link")
            pair=tuple(sorted((s,t)))
            if pair in actual_links:
                raise ValueError("Duplicate verified station link")
            actual_links.append(pair)
    seen={s:sum(s in pair for pair in actual_links) for s in stations}
    pending=[next(iter(stations))]
    visited=set()
    while pending:
        s=pending.pop()
        if s in visited:continue
        visited.add(s)
        for a,b in actual_links:
            if a==s:pending.append(b)
            elif b==s:pending.append(a)
    counts={g:sum(g in ids for ids in vis.values()) for g in marks}
    if any(not v for v in vis.values()):
        issues.append("At least one station sees no marks")
    if any(c==0 for c in counts.values()):
        issues.append("At least one mark is uncovered")
    if len(visited)!=len(stations):
        issues.append("Station graph disconnected under supplied visibility model")
    return vis, actual_links, counts, issues, len(visited)==len(stations)


def normal_matrix(stations, marks, vis, distance_sigma_mm, angle_sigma_arcsec,
                  mode, station_pairs):
    """Build A^T P A using the derivatives in BuildRawNormalMatrix.

    Source uses Vector3 float coordinates. This implementation uses double
    precision to evaluate the same mathematical formula; it does not promise
    floating-point bit identity.
    """
    dim=2 if mode=="2d" else 3
    ids=list(stations)+list(marks)
    lookup={name:slice(i*dim,(i+1)*dim) for i,name in enumerate(ids)}
    n=dim*len(ids)
    N=np.zeros((n,n))
    obs={"station_mark_distances":0,"horizontal_angles":0,"vertical_angle_differences":0,"station_station_distances":0}
    wd=1/max(1e-6,positive(distance_sigma_mm,"distance_sigma_mm")/1000)**2
    wa=1/math.radians(positive(angle_sigma_arcsec,"angle_sigma_arcsec")/3600)**2
    def accumulate(row,w):
        # Match source's discard threshold for row elements.
        row[np.abs(row)<1e-16]=0
        N[:,:] += w*np.outer(row,row)
    def distance(s,g,d,kind):
        r=np.linalg.norm(d)
        if r<1e-6:return
        row=np.zeros(n);row[lookup[s]]=-d/r;row[lookup[g]]=d/r
        accumulate(row,wd);obs[kind]+=1
    def hgrad(d):
        x,z=plan(d,mode);h2=x*x+z*z
        if h2<=1e-12:return None
        return np.array([z/h2,-x/h2]) if dim==2 else np.array([z/h2,0,-x/h2])
    def vgrad(d):
        x,y,z=d;r2=x*x+y*y+z*z;h=math.hypot(x,z)
        if r2<=1e-12 or h<=1e-6:return None
        return np.array([-x*y/(r2*h),h/r2,-z*y/(r2*h)])
    for s,p in stations.items():
        for g in vis[s]:
            distance(s,g,marks[g]-p,"station_mark_distances")
        for g1,g2 in itertools.combinations(vis[s],2):
            p1,p2=marks[g1]-p,marks[g2]-p
            for grad,kind in [(hgrad,"horizontal_angles")]+([(vgrad,"vertical_angle_differences")] if dim==3 else []):
                v1,v2=grad(p1),grad(p2)
                if v1 is None or v2 is None:continue
                row=np.zeros(n)
                row[lookup[g1]]=v1;row[lookup[g2]]=-v2
                row[lookup[s]]=-v1+v2
                accumulate(row,wa);obs[kind]+=1
    for s,t in station_pairs:
        distance(s,t,stations[t]-stations[s],"station_station_distances")
    return (N+N.T)/2, obs


def jacobi_legacy(A, max_iter=200):
    """Reproduce the source's maximum-pivot rotations and stopping rule."""
    D=A.copy()
    n=len(D)
    i,j=np.triu_indices(n,1)
    iterations=0
    for _ in range(max_iter):
        qidx=int(np.argmax(np.abs(D[i,j])))
        p,q=int(i[qidx]),int(j[qidx])
        if abs(D[p,q])<1e-12:break
        phi=.5*math.atan2(2*D[p,q],D[q,q]-D[p,p])
        c,s=math.cos(phi),math.sin(phi)
        pp,qq,pq=D[p,p],D[q,q],D[p,q]
        D[p,p]=c*c*pp-2*s*c*pq+s*s*qq
        D[q,q]=s*s*pp+2*s*c*pq+c*c*qq
        D[p,q]=D[q,p]=0
        ids=[r for r in range(n) if r not in (p,q)]
        xp,xq=D[ids,p].copy(),D[ids,q].copy()
        D[ids,p]=D[p,ids]=c*xp-s*xq
        D[ids,q]=D[q,ids]=s*xp+c*xq
        iterations+=1
    return np.sort(D.diagonal()),iterations,float(np.max(np.abs(D[i,j])))


def ratio(eig, index, threshold):
    if len(eig)<=index or eig[-1]<=0:return None
    if eig[index]<threshold or eig[index]<=0:return "inf"
    return float(eig[-1]/eig[index])


def spectrum(N,mode):
    eigen=np.linalg.eigvalsh(N)
    largest=float(eigen[-1])
    if largest<=0:
        return {"rank":0,"nullity":len(eigen),"indicator":None,"eigenvalues":eigen.tolist()}
    threshold=largest*1e-12
    rank=int(np.count_nonzero(eigen>=threshold))
    out={"matrix_dimension":len(eigen),"rank":rank,"nullity":len(eigen)-rank,
         "relative_threshold":1e-12,
         "eigenvalues":eigen.tolist(),
         "positive_spectrum_condition":float(largest/eigen[-rank]) if rank else None}
    if mode=="3d":
        legacy,iters,remaining=jacobi_legacy(N)
        out.update(K8=ratio(eigen,7,threshold),
                   K8_legacy_200=ratio(legacy,7,max(legacy)*1e-12),
                   legacy_rotations=iters,
                   legacy_max_offdiag=remaining,
                   legacy_max_offdiag_relative=remaining/largest,
                   legacy_converged=remaining<1e-12)
    else:
        out.update(K4_planar=ratio(eigen,3,threshold))
    return out


def evaluate(scene,design,mode,visibility_basis,link_policy):
    s,g,polys,allowed=points_from_pixels(scene,design,mode)
    if visibility_basis=="mask" and not polys and not scene.get("explicit_no_obstacles"):
        raise ValueError("Mapped obstacle polygons required, or explicit_no_obstacles=true")
    vis,links,counts,issues,connected=make_connections(scene,design,s,g,polys,allowed,mode,visibility_basis)
    pairs=list(itertools.combinations(s,2)) if link_policy=="source" else links
    N,observations=normal_matrix(s,g,vis,scene["distance_sigma_mm"],scene["angle_sigma_arcsec"],mode,pairs)
    loss=sum(all(n-(g0 in vis[st])>=1 for g0,n in counts.items()) for st in s)
    res={"scenario":scene.get("name"),"mode":mode,"height_basis":scene.get("height_basis") if mode=="3d" else None,
         "metres_per_pixel":scene["metres_per_pixel"],"visibility_basis":visibility_basis,
         "station_pairs_policy":link_policy,"distance_sigma_mm":scene["distance_sigma_mm"],
         "angle_sigma_arcsec":scene["angle_sigma_arcsec"],"station_count":len(s),
         "mark_count":len(g),"connections_station_mark":vis,"station_links_in_visibility_model":links,
         "station_graph_connected":connected,
         "coverage":counts,"covered_marks":sum(v>=1 for v in counts.values()),
         "repeated_marks":sum(v>=2 for v in counts.values()),
         "station_removals_retaining_all_marks":loss,
         "planning_checks_passed":not issues,"issues":issues,"matrix_observations":observations,
         "spectral":spectrum(N,mode)}
    # Persist the exact original pixel coordinates used for this calculation.
    # The browser must not infer coordinates from links or the normal matrix.
    def layout(records, points):
        out=[]
        for record in records:
            name=str(record["id"])
            item={"id":name,"pixel":finite_vector(record["pixel"],2,"pixel").tolist()}
            if mode=="3d":
                item["y_m"]=float(points[name][1])
            out.append(item)
        return out
    res.update(
        result_format_version=2,
        image_size_px=finite_vector(scene["image_size_px"],2,"image_size_px").tolist() if scene.get("image_size_px") is not None else None,
        origin_px=finite_vector(scene.get("origin_px",[0,0]),2,"origin_px").tolist(),
        stations=layout(design["stations"],s),
        marks=layout(scene["marks"],g),
    )
    return res,N


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("scene",help="same scene JSON for all tested networks")
    p.add_argument("design",help="JSON of selected station pixel coordinates")
    p.add_argument("--mode",choices=("2d","3d"),required=True)
    p.add_argument("--visibility",choices=("mask","verified"),default="mask")
    p.add_argument("--station-pairs",choices=("source","visible"),default="source",
                   help="source = all station pairs as in BuildRawNormalMatrix; visible = physically screened pairs, a separate mathematical model")
    p.add_argument("--out",help="output CSV or JSON path; writes readable CSV plus detailed JSON")
    p.add_argument("--matrix",action="store_true",help="also export the raw normal matrix as .N.csv")
    args=p.parse_args()
    res,N=evaluate(read_json(args.scene),read_json(args.design),args.mode,args.visibility,args.station_pairs)
    content=json.dumps(res,ensure_ascii=False,allow_nan=False,indent=2)
    if args.out:
        from report_csv import row_from_result, write_rows
        dst=Path(args.out)
        if dst.suffix.lower() not in (".csv", ".json"):
            p.error("--out must end in .csv or .json")
        dst.parent.mkdir(parents=True,exist_ok=True)
        csv_path=dst.with_suffix(".csv")
        json_path=dst.with_suffix(".json")
        write_rows(csv_path,[row_from_result(Path(args.design).stem,res)])
        json_path.write_text(content+"\n",encoding="utf-8")
        if args.matrix:
            np.savetxt(dst.with_suffix(".N.csv"),N,delimiter=",",fmt="%.17g")
        print(f"CSV: {csv_path} | JSON: {json_path}")
    else:print(content)


if __name__=="__main__":
    main()
