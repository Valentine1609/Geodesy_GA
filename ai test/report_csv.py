"""Readable report for Russian Excel. Preserve full numerical precision in companion JSON."""
import csv
import math
from pathlib import Path

FIELDS = (
    ("design", "Вариант"),
    ("mode", "Режим расчета"),
    ("stations", "Станций"),
    ("marks", "Марок"),
    ("covered", "Наблюдаемых марок"),
    ("repeated", "Марок с 2 и более станций"),
    ("connected", "Связность станций"),
    ("removal", "Станций, исключение которых сохраняет покрытие"),
    ("observations", "Число наблюдений в N"),
    ("dimension", "Размерность N"),
    ("rank", "Ранг N"),
    ("nullity", "Дефект ранга N"),
    ("K4", "Число обусловленности K4 (2D)"),
    ("K8", "Показатель K8 (3D)"),
    ("positive", "Отношение положительных собственных чисел"),
    ("legacy", "K8 из 200 итераций Якоби (3D)"),
    ("legacy_converged", "Сходимость Якоби"),
    ("planning", "Проверка схемы"),
    ("spectral", "Оценка обусловленности"),
    ("station_pairs", "Учет связей станций"),
    ("issues", "Замечания"),
)

def fmt(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if value == "inf" or isinstance(value, float) and math.isinf(value):
        return "Бесконечность"
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:.2f}".replace(".", ",")
    return value

def row_from_result(name, result):
    s = result["spectral"]
    mode = result["mode"]
    k = s.get("K4_planar" if mode == "2d" else "K8")
    nullity=s["nullity"]
    if k == "inf":
        status="Вырожденная сверх порога критерия"
    elif k is None:
        status="Не определено"
    else:
        status="Конечное значение"
    if mode=="2d" and nullity>3:
        status="Дополнительный дефект ранга: "+str(nullity-3)
    return dict(
        design=name, mode=mode.upper(), stations=result["station_count"],
        marks=result["mark_count"], covered=result["covered_marks"],
        repeated=result["repeated_marks"], connected=result["station_graph_connected"],
        removal=result["station_removals_retaining_all_marks"],
        observations=sum(result["matrix_observations"].values()),
        dimension=s.get("matrix_dimension",s["rank"]+s["nullity"]),
        rank=s["rank"], nullity=nullity, K4=s.get("K4_planar"),
        K8=s.get("K8"), positive=s.get("positive_spectrum_condition"),
        legacy=s.get("K8_legacy_200"), legacy_converged=s.get("legacy_converged"),
        planning="Пройдена" if result["planning_checks_passed"] else "Есть замечания",
        spectral=status,
        station_pairs={"source":"Все пары (как в исходном алгоритме)", "visible":"Только видимые пары"}.get(result["station_pairs_policy"],result["station_pairs_policy"]),
        issues=" | ".join(result["issues"])
    )

def write_rows(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([label for _, label in FIELDS])
        for row in rows:
            writer.writerow([fmt(row.get(key)) for key, _ in FIELDS])
