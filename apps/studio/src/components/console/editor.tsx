"use client";

import { python } from "@codemirror/lang-python";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { EditorState, Prec, StateEffect, StateField } from "@codemirror/state";
import { Decoration, EditorView, keymap, type DecorationSet } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";
import { basicSetup } from "codemirror";
import { useEffect, useImperativeHandle, useRef, type Ref } from "react";
import { cn } from "@/lib/utils";

const look = EditorView.theme({
  "&": { height: "100%", fontSize: "12.5px", backgroundColor: "var(--surface)", color: "var(--ink)" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: "var(--font-mono)", lineHeight: "1.6" },
  ".cm-gutters": { backgroundColor: "var(--surface)", color: "var(--ink-3)", borderRight: "1px solid var(--line)" },
  ".cm-activeLineGutter, .cm-activeLine": { backgroundColor: "color-mix(in srgb, var(--hover) 55%, transparent)" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground": { backgroundColor: "color-mix(in srgb, var(--accent-line) 32%, transparent) !important" },
  ".cm-cursor": { borderLeftColor: "var(--ink)" },
  ".cm-foldPlaceholder": { backgroundColor: "var(--inset)", border: "1px solid var(--line)", color: "var(--ink-3)" },
  ".cm-tooltip, .cm-panels": { backgroundColor: "var(--surface)", color: "var(--ink)", border: "1px solid var(--line)" },
  ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "var(--accent)", color: "#fff" },
  ".cm-matchingBracket": { backgroundColor: "var(--accent-wash)", outline: "1px solid var(--accent-line)" },
  ".cm-wrong": { backgroundColor: "var(--crit-wash)", boxShadow: "inset 2px 0 var(--crit)" },
});
const colours = HighlightStyle.define([
  { tag: [t.keyword, t.operatorKeyword, t.bool, t.null], color: "var(--accent-ink)" }, { tag: [t.string, t.special(t.string)], color: "var(--good-ink)" }, { tag: t.comment, color: "var(--ink-3)" },
  { tag: t.number, color: "var(--warn-ink)" }, { tag: [t.function(t.definition(t.variableName)), t.className], fontWeight: "500" },
]);

const markLine = StateEffect.define<number | null>();
const marked = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(old, tr) {
    for (const e of tr.effects) if (e.is(markLine)) return e.value && e.value <= tr.state.doc.lines ? Decoration.set([Decoration.line({ class: "cm-wrong" }).range(tr.state.doc.line(e.value).from)]) : Decoration.none;
    return tr.docChanged ? Decoration.none : old;
  },
  provide: (f) => EditorView.decorations.from(f),
});

export interface EditorHandle { show: (line: number, wrong?: boolean) => void; clear: () => void }
interface Props { value: string; onChange?: (value: string) => void; onRun?: () => void; label: string; plain?: boolean; className?: string; ref?: Ref<EditorHandle> }

/** A code editor. ⌘↵ or Ctrl ↵ runs the program. */
export function Editor({ value, onChange, onRun, label, plain, className, ref }: Props) {
  const box = useRef<HTMLDivElement>(null), view = useRef<EditorView | null>(null), calls = useRef({ onChange, onRun });
  useEffect(() => { calls.current = { onChange, onRun }; });
  useEffect(() => {
    const v = new EditorView({
      parent: box.current!,
      state: EditorState.create({ doc: value, extensions: [
        Prec.highest(keymap.of([{ key: "Mod-Enter", run: () => { calls.current.onRun?.(); return true; } }, { key: "Mod-s", run: () => true }])),
        basicSetup, ...(plain ? [] : [python()]), syntaxHighlighting(colours), look, marked, EditorState.tabSize.of(4), EditorState.readOnly.of(!onChange), EditorView.contentAttributes.of({ "aria-label": label, tabindex: "0" }),
        EditorView.updateListener.of((u) => { if (u.docChanged) calls.current.onChange?.(u.state.doc.toString()); }),
      ] }),
    });
    view.current = v;
    return () => v.destroy();
  }, [label, plain]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const v = view.current;
    if (v && v.state.doc.toString() !== value) v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: value } });
  }, [value]);
  useImperativeHandle(ref, () => ({
    show(line, wrong) {
      const v = view.current;
      if (!v || line < 1 || line > v.state.doc.lines) return;
      const at = v.state.doc.line(line);
      v.dispatch({ ...(wrong ? {} : { selection: { anchor: at.from } }), effects: [EditorView.scrollIntoView(at.from, { y: "center" }), ...(wrong ? [markLine.of(line)] : [])] });
      if (!wrong) v.focus();
    },
    clear: () => view.current?.dispatch({ effects: markLine.of(null) }),
  }), []);
  return <div ref={box} className={cn("min-h-0 min-w-0 overflow-hidden", className)} />;
}
