import { useLayoutEffect, useRef, useState } from "react";
import { AlertTriangle, CloudDownload, Download, FilePlus2, FileText, Loader2, RefreshCw } from "lucide-react";
import type { Paper } from "../../types";
import type { LocalHighlightRect } from "../../ui-types";
import { annotationHighlightRects, colorWithAlpha, flattenHighlightRects, rotateHighlightRect, tightenHighlightRect } from "../../lib/utils";

export function PdfStatusPlaceholder({
  status,
  fileName,
  fileUrl,
  onRetry,
  onParse,
  parseDisabled,
  onAttachPdf,
  attachDisabled,
  onDownloadRemote,
  downloadDisabled,
  onDownloadArxivPdf,
  arxivDownloadDisabled
}: {
  status: "loading" | "slow" | "error" | "empty" | "remote";
  fileName?: string;
  fileUrl?: string;
  onRetry?: () => void;
  onParse?: () => void;
  parseDisabled?: boolean;
  onAttachPdf?: () => void;
  attachDisabled?: boolean;
  onDownloadRemote?: () => void;
  downloadDisabled?: boolean;
  onDownloadArxivPdf?: () => void;
  arxivDownloadDisabled?: boolean;
}) {
  const copy = {
    loading: {
      title: "正在加载 PDF",
      detail: fileName ? `正在打开 ${fileName}` : "正在准备预览。"
    },
    slow: {
      title: "PDF 预览加载较慢",
      detail: "可以继续等待，也可以直接打开原文件，右侧助手仍可使用已解析文本。"
    },
    error: {
      title: "PDF 预览失败",
      detail: "文件可能被移动、占用，或当前预览器无法读取。"
    },
    empty: {
      title: "这篇文献没有可用 PDF",
      detail: "可以先维护元数据，也可以直接给当前文献关联一个本地 PDF。"
    },
    remote: {
      title: "PDF 在 Mendeley 云端",
      detail: downloadDisabled
        ? `${fileName ? `${fileName} 正在后台下载` : "正在从 Mendeley 云端后台下载"}，期间可自由切换到其他论文页，下载完成后会自动保存。`
        : fileName
          ? `${fileName} 尚未下载到本机。下载后会自动保存，期间切换其他论文不会中断。`
          : "这个文件尚未下载到本机。下载后会自动保存，期间切换其他论文不会中断。"
    }
  }[status];

  return (
    <div className={`pdf-placeholder pdf-placeholder-${status}`}>
      <FileText size={24} />
      <strong>{copy.title}</strong>
      <span>{copy.detail}</span>
      <div className="pdf-placeholder-actions">
        {fileUrl && (
          <a className="button-link" href={fileUrl} target="_blank" rel="noreferrer">
            <Download size={15} />
            打开 PDF
          </a>
        )}
        {onRetry && (
          <button onClick={onRetry}>
            <RefreshCw size={15} />
            重试预览
          </button>
        )}
        {onDownloadRemote && (
          <button className="primary-action" onClick={onDownloadRemote} disabled={downloadDisabled}>
            {downloadDisabled ? <Loader2 className="spin" size={15} /> : <CloudDownload size={15} />}
            {downloadDisabled ? "下载中" : "下载到本地"}
          </button>
        )}
        {onDownloadArxivPdf && (
          <button className="primary-action" onClick={onDownloadArxivPdf} disabled={arxivDownloadDisabled}>
            {arxivDownloadDisabled ? <Loader2 className="spin" size={15} /> : <CloudDownload size={15} />}
            {arxivDownloadDisabled ? "下载中" : "下载 arXiv PDF"}
          </button>
        )}
        {onAttachPdf && (
          <button className={status === "remote" || onDownloadArxivPdf ? undefined : "primary-action"} onClick={onAttachPdf} disabled={attachDisabled}>
            <FilePlus2 size={15} />
            关联 PDF
          </button>
        )}
        {onParse && (
          <button onClick={onParse} disabled={parseDisabled}>
            <FileText size={15} />
            重新解析
          </button>
        )}
      </div>
    </div>
  );
}

export function PdfPageLoading({ pageNumber, compact = false }: { pageNumber: number; compact?: boolean }) {
  return (
    <div className={`pdf-page-loading ${compact ? "compact" : ""}`}>
      <Loader2 className="spin" size={compact ? 18 : 22} />
      <span>{compact ? `第 ${pageNumber} 页滚动到附近时渲染` : `正在渲染第 ${pageNumber} 页`}</span>
    </div>
  );
}

export function PdfPageError({ pageNumber, message, onRetry }: { pageNumber: number; message?: string; onRetry: () => void }) {
  return (
    <div className="pdf-page-loading pdf-page-error">
      <AlertTriangle size={22} />
      <strong>第 {pageNumber} 页渲染失败</strong>
      <span>{message || "PDF.js 无法渲染这一页，可以重试预览或打开原 PDF 查看。"}</span>
      <button onClick={onRetry} type="button">
        <RefreshCw size={15} />
        重试预览
      </button>
    </div>
  );
}

export function HighlightLayer({ annotations, pageNumber, rotation }: { annotations: NonNullable<Paper["annotations"]>; pageNumber: number; rotation: number }) {
  const layerRef = useRef<HTMLDivElement | null>(null);
  // PDF.js 的文本层是异步渲染的：高亮层首帧时文本层往往还不存在，钳制会空跑。
  // 监听页面帧内的 DOM 变化，文本层就绪后强制重渲染一次，让钳制真正生效。
  const [textLayerTick, setTextLayerTick] = useState(0);
  useLayoutEffect(() => {
    const frame = layerRef.current?.closest<HTMLElement>(".pdf-page-frame");
    if (!frame || typeof MutationObserver === "undefined") {
      return;
    }
    let scheduled = false;
    const observer = new MutationObserver(() => {
      if (scheduled) {
        return;
      }
      scheduled = true;
      requestAnimationFrame(() => {
        scheduled = false;
        setTextLayerTick((value) => value + 1);
      });
    });
    observer.observe(frame, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  // Annotations arrive newest-first; flattenHighlightRects keeps the topmost
  // (newest) annotation visible where highlights overlap and renders every
  // region exactly once, so colors never stack into darker shades.
  const flattened = flattenHighlightRects(
    annotations.flatMap((annotation) =>
      annotationHighlightRects(annotation, pageNumber).map((rect) => ({
        rect: rotateHighlightRect(tightenHighlightRect(rect), rotation),
        color: annotation.color
      }))
    )
  );
  // Clamp each row's right edge to the actual glyph extent of the text layer:
  // stored selection rects may include the full item box width, which paints
  // blank page area right of the text. This also corrects older annotations
  // saved before the save-time trim existed.
  const frame =
    layerRef.current?.closest<HTMLElement>(".pdf-page-frame") ??
    (typeof document !== "undefined"
      ? document.querySelector<HTMLElement>(`.pdf-page-frame[data-page-number="${pageNumber}"]`)
      : null);
  void textLayerTick; // 文本层就绪后触发重渲染，重新执行下方钳制
  const clamped = frame ? clampHighlightsToText(flattened, frame) : flattened;

  if (clamped.length === 0) {
    return null;
  }

  return (
    <div className="highlight-layer" aria-hidden="true" ref={layerRef}>
      {clamped.map((segment, index) => (
        <span
          // eslint-disable-next-line react/no-array-index-key
          key={index}
          className="pdf-highlight-segment"
          style={{
            left: `${segment.rect.x * 100}%`,
            top: `${segment.rect.y * 100}%`,
            width: `${segment.rect.width * 100}%`,
            height: `${segment.rect.height * 100}%`,
            backgroundColor: colorWithAlpha(segment.color, 0.36)
          }}
        />
      ))}
    </div>
  );
}

function clampHighlightsToText(
  segments: Array<{ rect: LocalHighlightRect; color: string }>,
  frame: HTMLElement
): Array<{ rect: LocalHighlightRect; color: string }> {
  const frameRect = frame.getBoundingClientRect();
  if (frameRect.width <= 0 || frameRect.height <= 0) {
    return segments;
  }
  // react-pdf 的文本层类名是 react-pdf__Page__textLayer（双下划线）。
  const textLayer = frame.querySelector<HTMLElement>(".react-pdf__Page__textLayer, .textLayer");
  if (!textLayer) {
    return segments;
  }
  // pdf.js 逐 span 追加文本，最后才追加 .endOfContent 结束标记；在此之前
  // 文本层不完整，用不完整的 span 计算钳制会把部分行切错。等到结束标记出现再应用。
  if (!textLayer.querySelector(".endOfContent")) {
    return segments;
  }
  const items: Array<{ top: number; bottom: number; left: number; right: number; height: number; text: string }> = [];
  for (const child of Array.from(textLayer.children)) {
    if (child.tagName !== "SPAN") {
      continue;
    }
    const element = child as HTMLElement;
    const rect = element.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      items.push({
        top: rect.top,
        bottom: rect.bottom,
        left: rect.left,
        right: rect.right,
        height: rect.height,
        text: element.textContent ?? ""
      });
    }
  }
  if (items.length === 0) {
    return segments;
  }
  const tolerance = frameRect.width * 0.002;
  return segments.map((segment) => {
    const segLeft = segment.rect.x * frameRect.width;
    const segRight0 = (segment.rect.x + segment.rect.width) * frameRect.width;
    const segTop = segment.rect.y * frameRect.height;
    const segBottom = (segment.rect.y + segment.rect.height) * frameRect.height;
    // 只匹配该行的文本项：用文本项垂直中心是否落在高亮区间内判断，
    // 避免把相邻行/页脚项误当成同一行（此前 5% 页高容差会跨 3 行）。
    const rowItems = items.filter((item) => {
      const center = (item.top + item.bottom) / 2;
      return (
        center >= segTop - 1 &&
        center <= segBottom + 1 &&
        item.right >= segLeft - 1 &&
        item.left <= segRight0 + 1
      );
    });
    if (rowItems.length === 0) {
      return segment;
    }
    const maxRight = Math.max(...rowItems.map((item) => item.right));
    let textRight = maxRight;
    const rightmost = rowItems.filter((item) => Math.abs(item.right - maxRight) < 2);
    for (const item of rightmost) {
      // 仅扣除尾随空格宽度：按平均字符宽度估算，并设收缩上限（最多一个
      // 行高的一半），避免把整行文字切开。
      const trailing = (item.text.match(/\s+$/) ?? [""])[0].length;
      if (trailing > 0 && item.text.length > trailing) {
        const charWidth = (item.right - item.left) / Math.max(item.text.length, 1);
        textRight = Math.min(textRight, item.right - charWidth * trailing);
      }
    }
    const shrinkCap = Math.max(...rightmost.map((item) => item.height / 2), frameRect.width * 0.008);
    textRight = Math.max(textRight, maxRight - shrinkCap);
    const clampedRight = (textRight + tolerance - frameRect.left) / frameRect.width;
    const right = Math.min(segRight0 / frameRect.width, clampedRight);
    if (right <= segment.rect.x + 0.002) {
      return segment;
    }
    return { ...segment, rect: { ...segment.rect, width: right - segment.rect.x } };
  });
}
