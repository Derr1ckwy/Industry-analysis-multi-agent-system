from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def render_trend_chart(
    storage_dir: Path, task_id: str, report_id: str, records: list[dict]
) -> str | None:
    if not records:
        return None
    records = sorted(records, key=lambda item: item["month"])[-12:]
    width, height = 1200, 620
    image = Image.new("RGB", (width, height), "#f8faf9")
    draw = ImageDraw.Draw(image)
    title_font = _font(30, bold=True)
    label_font = _font(18)
    small_font = _font(16)
    latest_month = records[-1]["month"]
    draw.text((58, 30), f"{latest_month} 新能源汽车月度销量趋势", fill="#1f4335", font=title_font)
    draw.text((58, 76), "销量（辆）", fill="#5b6e63", font=label_font)

    left, top, right, bottom = 100, 130, 1140, 500
    values = [int(item["sales_volume"]) for item in records]
    minimum, maximum = min(values), max(values)
    lower = min(0, minimum)
    upper = max(1, maximum)
    if upper == lower:
        upper = lower + 1

    def x_for(index: int) -> float:
        if len(records) == 1:
            return (left + right) / 2
        return left + index * (right - left) / (len(records) - 1)

    def y_for(value: int) -> float:
        return bottom - (value - lower) / (upper - lower) * (bottom - top)

    for index in range(5):
        value = lower + (upper - lower) * index / 4
        y = y_for(value)
        draw.line((left, y, right, y), fill="#d8e1dc", width=1)
        draw.text((42, y - 10), _format_number(round(value)), fill="#64756c", font=small_font)

    points = [(x_for(index), y_for(value)) for index, value in enumerate(values)]
    if len(points) > 1:
        draw.line(points, fill="#26704d", width=4, joint="curve")
    for index, (x, y) in enumerate(points):
        radius = 7 if index == len(points) - 1 else 5
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill="#26704d")
        if index % 2 == 0 or index == len(points) - 1:
            draw.text(
                (x - 26, bottom + 22), records[index]["month"], fill="#64756c", font=small_font
            )
        if index == len(points) - 1:
            label = f"{values[index]:,} 辆"
            label_x = min(x - 60, right - 130)
            draw.text((label_x, y - 35), label, fill="#26704d", font=label_font)

    draw.text(
        (58, 548),
        "数据来自已保存销量记录；曲线仅表示月度变化，不代表预测。",
        fill="#64756c",
        font=small_font,
    )
    path = storage_dir / "charts" / task_id / f"report_v{report_id}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
    return path.relative_to(storage_dir).as_posix()


def _font(size: int, *, bold: bool = False):
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _format_number(value: int) -> str:
    return f"{value:,}"
