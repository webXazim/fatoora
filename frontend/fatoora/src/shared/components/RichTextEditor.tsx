import {
  type ClipboardEvent,
  type FormEvent,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  AlignCenter,
  AlignLeft,
  AlignRight,
  Bold,
  Code,
  Heading1,
  Italic,
  Link,
  List,
  ListOrdered,
  Pilcrow,
  Quote,
  Underline,
} from "lucide-react";
import "./RichTextEditor.css";

type RichTextEditorProps = {
  label?: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;
  minRows?: number;
  helperText?: string;
  maxPlainTextLength?: number;
  maxLineCount?: number;
  className?: string;
  showHeader?: boolean;
  compactLimits?: boolean;
};

type ToolbarAction = {
  label: string;
  icon: typeof Bold;
  command: string;
  value?: string;
  kind?: "command" | "link";
};

type ActiveFormats = {
  block: string;
  bold: boolean;
  italic: boolean;
  underline: boolean;
  unorderedList: boolean;
  orderedList: boolean;
  quote: boolean;
  code: boolean;
};

const ALLOWED_TAGS = new Set([
  "A",
  "B",
  "BLOCKQUOTE",
  "BR",
  "CODE",
  "DIV",
  "EM",
  "H3",
  "I",
  "LI",
  "OL",
  "P",
  "PRE",
  "SPAN",
  "STRONG",
  "U",
  "UL",
]);
const ALLOWED_ATTRS = new Set(["align", "href", "rel", "style", "target"]);
const SAFE_URL_PATTERN = /^(https?:|mailto:|tel:|\/)/i;
const DEFAULT_MAX_PLAIN_TEXT_LENGTH = 700;
const DEFAULT_MAX_LINE_COUNT = 20;

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => (
    {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    }[char] || char
  ));
}


function sanitizeUrl(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;

  const withProtocol = /^[a-z][a-z0-9+.-]*:/i.test(trimmed) || trimmed.startsWith("/")
    ? trimmed
    : `https://${trimmed}`;

  return SAFE_URL_PATTERN.test(withProtocol) ? withProtocol : null;
}

function normalizeHtml(value: string): string {
  const template = document.createElement("template");
  template.innerHTML = value;

  template.content.querySelectorAll("*").forEach((node) => {
    if (!ALLOWED_TAGS.has(node.tagName)) {
      node.replaceWith(...Array.from(node.childNodes));
      return;
    }

    Array.from(node.attributes).forEach((attr) => {
      const name = attr.name.toLowerCase();
      const attrValue = attr.value.trim();
      if (name.startsWith("on") || !ALLOWED_ATTRS.has(name)) {
        node.removeAttribute(attr.name);
        return;
      }
      if (name === "align") {
        if (!/^(left|center|right)$/i.test(attrValue)) {
          node.removeAttribute(attr.name);
          return;
        }
        node.removeAttribute(attr.name);
        node.setAttribute("style", `text-align: ${attrValue.toLowerCase()};`);
        return;
      }
      if (name === "style") {
        const alignMatch = attrValue.match(/(?:^|;)\s*text-align\s*:\s*(left|center|right)\s*(?:;|$)/i);
        if (!alignMatch) {
          node.removeAttribute(attr.name);
          return;
        }
        node.setAttribute("style", `text-align: ${alignMatch[1].toLowerCase()};`);
        return;
      }
      if (name === "href" && !SAFE_URL_PATTERN.test(attrValue)) {
        node.removeAttribute(attr.name);
        return;
      }
      if (name === "target" && attrValue === "_blank") {
        node.setAttribute("rel", "noopener noreferrer");
      }
    });
  });

  return template.innerHTML.trim();
}

function truncateHtmlByPlainText(value: string, maxLength: number): string {
  if (maxLength <= 0) return "";

  const template = document.createElement("template");
  template.innerHTML = value;
  let remaining = maxLength;

  const walk = (node: Node): boolean => {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = node.textContent || "";
      if (text.length <= remaining) {
        remaining -= text.length;
        return remaining > 0;
      }
      node.textContent = text.slice(0, remaining);
      remaining = 0;
      return false;
    }

    Array.from(node.childNodes).some((child) => {
      if (!walk(child)) {
        let sibling = child.nextSibling;
        while (sibling) {
          const nextSibling = sibling.nextSibling;
          sibling.parentNode?.removeChild(sibling);
          sibling = nextSibling;
        }
        return true;
      }
      return false;
    });

    return remaining > 0;
  };

  walk(template.content);
  return template.innerHTML.trim();
}

function normalizeAndLimitHtml(value: string, maxLength: number): string {
  const normalized = normalizeHtml(value);
  return htmlToPlainText(normalized).length > maxLength
    ? truncateHtmlByPlainText(normalized, maxLength)
    : normalized;
}

function isHtml(value: string): boolean {
  return /<\/?[a-z][\s\S]*>/i.test(value);
}

function textToHtml(value: string): string {
  if (!value.trim()) return "";
  if (isHtml(value)) return normalizeHtml(value);

  return value
    .split(/\n{2,}/)
    .map((block) => `<p>${escapeHtml(block).replace(/\n/g, "<br>")}</p>`)
    .join("");
}

function htmlToPlainText(html: string): string {
  const wrapper = document.createElement("div");
  wrapper.innerHTML = html;
  return wrapper.textContent || "";
}

function htmlToStructuredPlainText(html: string): string {
  const template = document.createElement("template");
  template.innerHTML = html;
  const chunks: string[] = [];
  const blockTags = new Set(["P", "DIV", "H3", "BLOCKQUOTE", "PRE", "LI"]);

  const ensureLineBreak = () => {
    if (!chunks.length) return;
    for (let index = chunks.length - 1; index >= 0; index -= 1) {
      const chunk = chunks[index];
      if (!chunk) continue;
      if (!chunk.endsWith("\n")) chunks.push("\n");
      return;
    }
  };

  const visit = (node: Node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      chunks.push(node.textContent || "");
      return;
    }

    if (!(node instanceof Element) && !(node instanceof DocumentFragment)) {
      return;
    }

    if (node instanceof Element && node.tagName === "BR") {
      ensureLineBreak();
      return;
    }

    const isBlock = node instanceof Element && blockTags.has(node.tagName);
    // Chromium contenteditable may emit `first line<div>second line</div>` after Enter.
    // Treat the opening block as a boundary too, otherwise the line counter reports
    // fewer lines than are visibly present and the server receives an ambiguous shape.
    if (isBlock) ensureLineBreak();
    node.childNodes.forEach(visit);
    if (isBlock) ensureLineBreak();
  };

  visit(template.content);
  return chunks.join("").replace(/\n{3,}/g, "\n\n").replace(/\n+$/g, "");
}

function countStructuredLines(html: string): number {
  const text = htmlToStructuredPlainText(html);
  if (!text.trim()) return 0;
  return text.split("\n").length;
}

function countStructuredLineBreaks(html: string): number {
  const text = htmlToStructuredPlainText(html);
  if (!text.trim()) return 0;
  return Math.max(0, text.split("\n").length - 1);
}

function limitInsertedPlainTextLines(value: string, allowedBreaks: number): string {
  if (allowedBreaks < 0) return "";
  let breaks = 0;
  let result = "";
  for (const char of value) {
    if (char === "\n") {
      if (breaks >= allowedBreaks) continue;
      breaks += 1;
    }
    result += char;
  }
  return result;
}

function normalizeBlockName(value: string): string {
  return value.replace(/[<>]/g, "").toLowerCase();
}

function getSelectionElement(editor: HTMLDivElement): Element | null {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return null;

  const node = selection.anchorNode;
  if (!node || !editor.contains(node)) return null;

  return node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
}

function findAncestorTag(editor: HTMLDivElement, tagName: string): boolean {
  const targetTag = tagName.toUpperCase();
  let element = getSelectionElement(editor);

  while (element && element !== editor) {
    if (element.tagName === targetTag) return true;
    element = element.parentElement;
  }

  return false;
}

function getSelectedListItems(editor: HTMLDivElement): HTMLLIElement[] {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return [];

  const range = selection.getRangeAt(0);
  if (!editor.contains(range.commonAncestorContainer)) return [];

  const items = Array.from(editor.querySelectorAll("li")).filter((item) => {
    if (selection.isCollapsed) {
      return item.contains(selection.anchorNode);
    }
    try {
      return range.intersectsNode(item);
    } catch {
      return false;
    }
  });

  return items;
}

function getDirectSelectedListItems(editor: HTMLDivElement): HTMLLIElement[] {
  const items = getSelectedListItems(editor);
  return items.filter((item) => !items.some((other) => other !== item && other.contains(item)));
}

function unwrapElement(element: Element): void {
  const parent = element.parentNode;
  if (!parent) return;
  while (element.firstChild) {
    parent.insertBefore(element.firstChild, element);
  }
  parent.removeChild(element);
}

function normalizeListItemBlocks(items: HTMLLIElement[], block: string): boolean {
  if (!items.length) return false;

  items.forEach((item) => {
    item.querySelectorAll("h3, blockquote, pre, p, div").forEach((element) => {
      if (element.closest("li") === item) {
        unwrapElement(element);
      }
    });

    if (block !== "p") {
      const wrapper = document.createElement(block);
      while (item.firstChild) {
        wrapper.appendChild(item.firstChild);
      }
      item.appendChild(wrapper);
    }
  });

  return true;
}

function selectionIsCollapsed(editor: HTMLDivElement): boolean {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return true;
  const range = selection.getRangeAt(0);
  return !editor.contains(range.commonAncestorContainer) || range.collapsed;
}

export default function RichTextEditor({
  label = "Text editor",
  value,
  onChange,
  disabled = false,
  placeholder,
  minRows = 12,
  helperText,
  maxPlainTextLength = DEFAULT_MAX_PLAIN_TEXT_LENGTH,
  maxLineCount = DEFAULT_MAX_LINE_COUNT,
  className = "",
  showHeader = true,
  compactLimits = false,
}: RichTextEditorProps) {
  const editorRef = useRef<HTMLDivElement | null>(null);
  const lastHtmlRef = useRef("");
  const resizeFrameRef = useRef<number | null>(null);
  const savedSelectionRef = useRef<Range | null>(null);
  const [activeFormats, setActiveFormats] = useState<ActiveFormats>({
    block: "p",
    bold: false,
    italic: false,
    underline: false,
    unorderedList: false,
    orderedList: false,
    quote: false,
    code: false,
  });

  const resizeEditor = useCallback(() => {
    const editor = editorRef.current;
    if (!editor) return;
    const minimumHeight = Math.max(156, minRows * 18);
    editor.style.height = "auto";
    editor.style.height = `${Math.ceil(Math.max(minimumHeight, editor.scrollHeight + 2))}px`;
  }, [minRows]);

  const scheduleResizeEditor = useCallback(() => {
    if (resizeFrameRef.current !== null) {
      window.cancelAnimationFrame(resizeFrameRef.current);
    }
    resizeFrameRef.current = window.requestAnimationFrame(() => {
      resizeFrameRef.current = null;
      resizeEditor();
    });
  }, [resizeEditor]);

  useEffect(() => {
    const editor = editorRef.current;
    if (!editor) return;
    const nextHtml = normalizeAndLimitHtml(textToHtml(value), maxPlainTextLength);
    if (nextHtml === lastHtmlRef.current) {
      scheduleResizeEditor();
      return;
    }
    editor.innerHTML = nextHtml;
    lastHtmlRef.current = nextHtml;
    scheduleResizeEditor();
  }, [maxPlainTextLength, scheduleResizeEditor, value]);

  useEffect(() => () => {
    if (resizeFrameRef.current !== null) {
      window.cancelAnimationFrame(resizeFrameRef.current);
    }
  }, []);

  useLayoutEffect(() => {
    resizeEditor();
  }, [resizeEditor, value]);

  useEffect(() => {
    const editor = editorRef.current;
    if (!editor || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => scheduleResizeEditor());
    observer.observe(editor);
    return () => observer.disconnect();
  }, [scheduleResizeEditor]);

  useEffect(() => {
    const editor = editorRef.current;
    if (!editor || typeof MutationObserver === "undefined") return;
    const observer = new MutationObserver(() => scheduleResizeEditor());
    observer.observe(editor, {
      childList: true,
      characterData: true,
      subtree: true,
    });
    return () => observer.disconnect();
  }, [scheduleResizeEditor]);

  const emitChange = ({ normalizeDom = false } = {}) => {
    const editor = editorRef.current;
    if (!editor) return;
    const currentHtml = editor.innerHTML;
    const nextHtml = textToHtml(normalizeAndLimitHtml(currentHtml, maxPlainTextLength));
    if (normalizeDom && nextHtml !== currentHtml) {
      editor.innerHTML = nextHtml;
    }
    lastHtmlRef.current = nextHtml;
    onChange(nextHtml);
    scheduleResizeEditor();
  };

  const saveSelection = useCallback(() => {
    const editor = editorRef.current;
    const selection = window.getSelection();
    if (!editor || !selection || selection.rangeCount === 0) return;
    const range = selection.getRangeAt(0);
    if (!editor.contains(range.commonAncestorContainer)) return;
    savedSelectionRef.current = range.cloneRange();
  }, []);

  const restoreSelection = useCallback(() => {
    const editor = editorRef.current;
    const range = savedSelectionRef.current;
    const selection = window.getSelection();
    if (!editor || !range || !selection || !editor.contains(range.commonAncestorContainer)) return false;
    selection.removeAllRanges();
    selection.addRange(range);
    return true;
  }, []);

  const refreshActiveFormats = () => {
    const editor = editorRef.current;
    if (!editor) return;

    const selection = window.getSelection();
    const selectionInsideEditor = Boolean(selection?.anchorNode && editor.contains(selection.anchorNode));
    if (!selectionInsideEditor) return;
    saveSelection();

    const commandBlock = normalizeBlockName(String(document.queryCommandValue("formatBlock") || ""));
    const block =
      commandBlock ||
      (findAncestorTag(editor, "h3")
        ? "h3"
        : findAncestorTag(editor, "blockquote")
          ? "blockquote"
          : findAncestorTag(editor, "pre")
            ? "pre"
          : "p");
    const hasExplicitBold = findAncestorTag(editor, "strong") || findAncestorTag(editor, "b");

    setActiveFormats({
      block,
      bold: hasExplicitBold,
      italic: document.queryCommandState("italic"),
      underline: document.queryCommandState("underline"),
      unorderedList: document.queryCommandState("insertUnorderedList") || findAncestorTag(editor, "ul"),
      orderedList: document.queryCommandState("insertOrderedList") || findAncestorTag(editor, "ol"),
      quote: block === "blockquote" || findAncestorTag(editor, "blockquote"),
      code: block === "pre" || findAncestorTag(editor, "pre"),
    });
  };

  const runCommand = (command: string, commandValue?: string) => {
    if (disabled) return;
    const editor = editorRef.current;
    if (!editor) return;
    editor.focus();
    restoreSelection();

    if (command === "formatBlock" && commandValue) {
      const selectedListItems = getDirectSelectedListItems(editor);
      if (selectedListItems.length > 0 && ["p", "h3"].includes(commandValue)) {
        if (normalizeListItemBlocks(selectedListItems, commandValue)) {
          emitChange();
          saveSelection();
          refreshActiveFormats();
          return;
        }
      }
    }

    document.execCommand(command, false, commandValue);
    emitChange();
    saveSelection();
    refreshActiveFormats();
  };

  const plainTextLength = htmlToPlainText(value).length;
  const remainingCharacters = Math.max(0, maxPlainTextLength - plainTextLength);
  const structuredLineCount = countStructuredLines(value);
  const remainingLines = Math.max(0, maxLineCount - structuredLineCount);

  const handleBeforeInput = (event: FormEvent<HTMLDivElement>) => {
    const inputEvent = event.nativeEvent as InputEvent;
    if (!inputEvent.inputType?.startsWith("insert")) return;
    if (inputEvent.inputType === "insertParagraph" || inputEvent.inputType === "insertLineBreak") {
      if (remainingCharacters <= 0 || remainingLines <= 0) event.preventDefault();
      return;
    }
    const nextText = inputEvent.data || "";
    if (nextText && htmlToPlainText(editorRef.current?.innerHTML || "").length + nextText.length > maxPlainTextLength) {
      event.preventDefault();
    }
  };

  const handlePaste = (event: ClipboardEvent<HTMLDivElement>) => {
    if (disabled) return;
    const editor = editorRef.current;
    if (!editor) return;

    event.preventDefault();
    const currentLength = htmlToPlainText(editor.innerHTML).length;
    const currentBreaks = countStructuredLineBreaks(editor.innerHTML);
    const available = Math.max(0, maxPlainTextLength - currentLength);
    if (available <= 0) return;

    const availableBreaks = Math.max(0, maxLineCount - 1 - currentBreaks);
    const pastedText = limitInsertedPlainTextLines(
      event.clipboardData.getData("text/plain").slice(0, available),
      availableBreaks,
    );
    document.execCommand("insertText", false, pastedText);
    emitChange();
    saveSelection();
    refreshActiveFormats();
  };

  const insertLink = () => {
    if (disabled) return;
    const editor = editorRef.current;
    if (!editor) return;
    editor.focus();
    saveSelection();

    const rawUrl = window.prompt("Paste a web, email, phone, or relative link");
    if (rawUrl === null) return;

    const safeUrl = sanitizeUrl(rawUrl);
    if (!safeUrl) return;

    editor.focus();
    restoreSelection();
    if (selectionIsCollapsed(editor)) {
      document.execCommand(
        "insertHTML",
        false,
        `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(rawUrl.trim() || safeUrl)}</a>`,
      );
    } else {
      document.execCommand("createLink", false, safeUrl);
      editor.querySelectorAll(`a[href="${CSS.escape(safeUrl)}"]`).forEach((link) => {
        link.setAttribute("target", "_blank");
        link.setAttribute("rel", "noopener noreferrer");
      });
    }
    emitChange();
    saveSelection();
    refreshActiveFormats();
  };

  const handleAction = (action: ToolbarAction) => {
    if (action.kind === "link") {
      insertLink();
      return;
    }

    if (action.command === "formatBlock" && action.value === "blockquote" && activeFormats.quote) {
      runCommand("formatBlock", "p");
      return;
    }

    runCommand(action.command, action.value);
  };

  const actions: ToolbarAction[] = [
    { label: "Normal text", icon: Pilcrow, command: "formatBlock", value: "p" },
    { label: "Heading", icon: Heading1, command: "formatBlock", value: "h3" },
    { label: "Bold", icon: Bold, command: "bold" },
    { label: "Italic", icon: Italic, command: "italic" },
    { label: "Underline", icon: Underline, command: "underline" },
    { label: "Align left", icon: AlignLeft, command: "justifyLeft" },
    { label: "Align center", icon: AlignCenter, command: "justifyCenter" },
    { label: "Align right", icon: AlignRight, command: "justifyRight" },
    { label: "Bullet list", icon: List, command: "insertUnorderedList" },
    { label: "Numbered list", icon: ListOrdered, command: "insertOrderedList" },
    { label: "Quote", icon: Quote, command: "formatBlock", value: "blockquote" },
    { label: "Insert link", icon: Link, command: "createLink", kind: "link" },
    { label: "Code", icon: Code, command: "formatBlock", value: "pre" },
  ];

  const hasContent = htmlToPlainText(value).trim().length > 0;
  const isActionActive = (action: ToolbarAction): boolean => {
    if (action.command === "bold") return activeFormats.bold;
    if (action.command === "italic") return activeFormats.italic;
    if (action.command === "underline") return activeFormats.underline;
    if (action.command === "insertUnorderedList") return activeFormats.unorderedList;
    if (action.command === "insertOrderedList") return activeFormats.orderedList;
    if (action.command === "formatBlock" && action.value === "h3") return activeFormats.block === "h3";
    if (action.command === "formatBlock" && action.value === "blockquote") return activeFormats.quote;
    if (action.command === "formatBlock" && action.value === "pre") return activeFormats.code;
    if (action.command === "formatBlock" && action.value === "p") {
      return !activeFormats.quote && !activeFormats.code && activeFormats.block !== "h3";
    }
    return false;
  };

  useEffect(() => {
    const handleSelectionChange = () => refreshActiveFormats();
    document.addEventListener("selectionchange", handleSelectionChange);
    return () => document.removeEventListener("selectionchange", handleSelectionChange);
  });

  return (
    <div className={`rich-text-editor${className ? ` ${className}` : ""}`}>
      {showHeader ? (
        <div className="rich-text-editor__header">
          <div>
            <strong>{label}</strong>
            {helperText ? <p>{helperText}</p> : null}
          </div>
        </div>
      ) : null}

      <div className="rich-text-editor__toolbar" role="toolbar" aria-label={`${label} formatting`}>
        {actions.map((action) => {
          const { label: actionLabel, icon: Icon } = action;
          const active = isActionActive(action);
          return (
          <button
            key={actionLabel}
            type="button"
            onMouseDown={(event) => {
              event.preventDefault();
              restoreSelection();
            }}
            onClick={() => handleAction(action)}
            disabled={disabled}
            title={actionLabel}
            aria-label={actionLabel}
            aria-pressed={active}
            className={active ? "is-active" : ""}
          >
            <Icon size={16} aria-hidden="true" />
          </button>
          );
        })}
      </div>

      <div className="rich-text-editor__surface">
        {!hasContent && placeholder ? (
          <div className="rich-text-editor__placeholder">{placeholder}</div>
        ) : null}
        <div
          ref={editorRef}
          className="rich-text-editor__editable-control"
          contentEditable={!disabled}
          aria-label={label}
          role="textbox"
          aria-multiline="true"
          data-min-rows={minRows}
          data-max-plain-text-length={maxPlainTextLength}
          onInput={() => emitChange()}
          onBeforeInput={handleBeforeInput}
          onBlur={() => emitChange({ normalizeDom: true })}
          onFocus={() => {
            saveSelection();
            refreshActiveFormats();
          }}
          onKeyUp={() => {
            saveSelection();
            refreshActiveFormats();
          }}
          onMouseUp={() => {
            saveSelection();
            refreshActiveFormats();
          }}
          onSelect={saveSelection}
          onPaste={handlePaste}
          suppressContentEditableWarning
        />
      </div>
      <div className={`rich-text-editor__limits${compactLimits ? " rich-text-editor__limits--compact" : ""}`} aria-live="polite">
        {compactLimits ? (
          <>
            <span>{plainTextLength}/{maxPlainTextLength} characters</span>
            <span aria-hidden="true">·</span>
            <span>{structuredLineCount}/{maxLineCount} lines</span>
          </>
        ) : (
          <>
            <span>{plainTextLength}/{maxPlainTextLength} characters</span>
            <span>{remainingCharacters} left</span>
            <span>{structuredLineCount}/{maxLineCount} lines</span>
            <span>{remainingLines} left</span>
          </>
        )}
      </div>
    </div>
  );
}
