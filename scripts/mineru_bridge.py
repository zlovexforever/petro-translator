#!/usr/bin/env python3
"""MinerU 桥接脚本（增强版） — 在独立 Python 3.12 虚拟环境中运行

相比 oilgas-translator 版本的关键改进:
- 用 bbox IoU 匹配注入 _layout_type（替代脆弱的 cursor 顺序匹配）
- 从 para_blocks 提取排序序号用于后续 reading order 修正

用法:
    .venv_mineru/bin/python scripts/mineru_bridge.py <pdf_path> <output_dir>

输出:
    <output_dir>/content_list.json  — MinerU 解析结果
    <output_dir>/images/            — 提取的图片文件
"""

import json
import os
import sys
import time


def _compute_iou(bbox_a, bbox_b):
    """计算两个 bbox 的 IoU (Intersection over Union)

    bbox 格式: [x0, y0, x1, y1]
    """
    if not bbox_a or not bbox_b:
        return 0.0
    if len(bbox_a) < 4 or len(bbox_b) < 4:
        return 0.0

    x0 = max(bbox_a[0], bbox_b[0])
    y0 = max(bbox_a[1], bbox_b[1])
    x1 = min(bbox_a[2], bbox_b[2])
    y1 = min(bbox_a[3], bbox_b[3])

    inter = max(0, x1 - x0) * max(0, y1 - y0)
    if inter == 0:
        return 0.0

    area_a = max(0, bbox_a[2] - bbox_a[0]) * max(0, bbox_a[3] - bbox_a[1])
    area_b = max(0, bbox_b[2] - bbox_b[0]) * max(0, bbox_b[3] - bbox_b[1])
    union = area_a + area_b - inter

    return inter / union if union > 0 else 0.0


def _extract_bbox_from_item(item):
    """从 content_list item 中提取或推算 bbox

    优先使用 item 自带的 bbox，否则从 spans 推算
    """
    if "bbox" in item and item["bbox"]:
        return item["bbox"]

    # 从 spans 推算
    spans = item.get("spans", [])
    if not spans:
        return None

    x0 = min(s.get("bbox", [9999])[0] for s in spans if s.get("bbox"))
    y0 = min(s.get("bbox", [0, 9999])[1] for s in spans if s.get("bbox"))
    x1 = max(s.get("bbox", [0, 0, 0])[2] for s in spans if s.get("bbox") and len(s["bbox"]) >= 3)
    y1 = max(s.get("bbox", [0, 0, 0, 0])[3] for s in spans if s.get("bbox") and len(s["bbox"]) >= 4)

    if x0 < 9999 and y0 < 9999:
        return [x0, y0, x1, y1]
    return None


def _inject_layout_by_iou(content_list, middle_json):
    """用 bbox IoU 匹配为每个 content_list item 注入 _layout_type 和 _layout_bbox

    替代原有的 cursor 顺序匹配，一旦 MinerU 跳过/合并块也不会全部错位。
    同时注入 _para_order（para_block 在页内的序号）用于 reading order 修正。
    """
    try:
        middle = json.loads(middle_json)
    except (json.JSONDecodeError, TypeError):
        return

    # 按页构建 para_blocks 列表
    page_para_blocks = {}
    for page in middle.get("pdf_info", []):
        page_idx = page.get("page_idx", 0)
        blocks = []
        for order_idx, b in enumerate(page.get("para_blocks", [])):
            blocks.append({
                "type": b.get("type", "text"),
                "bbox": b.get("bbox"),
                "order": order_idx,
            })
        page_para_blocks[page_idx] = blocks

    # 跟踪已匹配的 para_blocks（避免重复匹配）
    matched_blocks = {}  # page_idx -> set of order indices

    for item in content_list:
        page_idx = item.get("page_idx", 0)
        item_bbox = _extract_bbox_from_item(item)
        if not item_bbox:
            continue

        para_blocks = page_para_blocks.get(page_idx, [])
        if not para_blocks:
            continue

        matched_set = matched_blocks.setdefault(page_idx, set())

        best_iou = 0.0
        best_pb = None
        for pb in para_blocks:
            if pb["order"] in matched_set:
                continue
            iou = _compute_iou(item_bbox, pb["bbox"])
            if iou > best_iou:
                best_iou = iou
                best_pb = pb

        # IoU 阈值: > 0.3 认为匹配
        if best_pb and best_iou > 0.3:
            item["_layout_type"] = best_pb["type"]
            if best_pb["bbox"]:
                item["_layout_bbox"] = best_pb["bbox"]
            item["_para_order"] = best_pb["order"]
            matched_set.add(best_pb["order"])


def main():
    if len(sys.argv) != 3:
        print(json.dumps({"error": f"Usage: {sys.argv[0]} <pdf_path> <output_dir>"}))
        sys.exit(1)

    pdf_path = sys.argv[1]
    output_dir = sys.argv[2]

    if not os.path.isfile(pdf_path):
        print(json.dumps({"error": f"PDF not found: {pdf_path}"}))
        sys.exit(1)

    os.makedirs(output_dir, exist_ok=True)
    image_dir = os.path.join(output_dir, "images")
    os.makedirs(image_dir, exist_ok=True)

    t0 = time.time()

    # 延迟导入 magic_pdf
    try:
        from magic_pdf.data.data_reader_writer import FileBasedDataWriter
        from magic_pdf.data.dataset import PymuDocDataset
        from magic_pdf.model.doc_analyze_by_custom_model import doc_analyze
        from magic_pdf.config.enums import SupportedPdfParseMethod
    except ImportError as e:
        print(json.dumps({"error": f"magic_pdf import failed: {e}"}))
        sys.exit(1)

    # 1. 读取 PDF
    with open(pdf_path, "rb") as f:
        pdf_bytes = f.read()

    # 2. 创建 Dataset
    ds = PymuDocDataset(pdf_bytes)

    # 3. 分类
    classify_result = ds.classify()
    is_ocr = classify_result == SupportedPdfParseMethod.OCR

    # 4. 模型推理
    infer_result = ds.apply(doc_analyze, ocr=is_ocr)

    # 5. 解析
    image_writer = FileBasedDataWriter(image_dir)
    if is_ocr:
        pipe_result = infer_result.pipe_ocr_mode(image_writer)
    else:
        pipe_result = infer_result.pipe_txt_mode(image_writer)

    # 6. 获取结构化内容
    image_dir_name = os.path.basename(image_dir)
    content_list = pipe_result.get_content_list(image_dir_name)

    # 7. markdown（调试用）
    markdown = pipe_result.get_markdown(image_dir_name)

    # 8. 用 bbox IoU 匹配注入 layout 元数据（关键改进）
    try:
        middle_json = pipe_result.get_middle_json()
        _inject_layout_by_iou(content_list, middle_json)
    except Exception:
        pass  # 布局注入尽力而为

    elapsed = time.time() - t0

    # 9. 保存结果
    result = {
        "status": "ok",
        "pdf_path": pdf_path,
        "classify": "ocr" if is_ocr else "txt",
        "elapsed_seconds": round(elapsed, 1),
        "content_list": content_list,
        "markdown": markdown,
        "image_dir": image_dir,
    }

    output_file = os.path.join(output_dir, "content_list.json")
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # stdout 精简输出
    summary = {
        "status": "ok",
        "classify": result["classify"],
        "elapsed_seconds": result["elapsed_seconds"],
        "content_count": len(content_list),
        "output_file": output_file,
        "image_dir": image_dir,
    }
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
