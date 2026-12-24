import bash from "highlight.js/lib/languages/bash";
import c from "highlight.js/lib/languages/c";
import cpp from "highlight.js/lib/languages/cpp";
import css from "highlight.js/lib/languages/css";
import csharp from "highlight.js/lib/languages/csharp";
import go from "highlight.js/lib/languages/go";
import ini from "highlight.js/lib/languages/ini";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import lua from "highlight.js/lib/languages/lua";
import python from "highlight.js/lib/languages/python";
import rust from "highlight.js/lib/languages/rust";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";
import { createLowlight } from "lowlight";
import { Fragment, useContext, useMemo } from "react";
import { Atlas } from "./context.js";
import { findName, mentions } from "./names.js";
import { Progress, useRead } from "./progress.jsx";

const highlighter = createLowlight({
  bash, c, cpp, csharp, go, javascript, json, lua, python, rust, typescript, xml, css, ini, sql, yaml,
});
// Headers are read as C++, the same way the parser reads them. GDScript reads closest to Python.
const EXTENSIONS = { mjs: "javascript", cjs: "javascript", h: "cpp", gd: "python" };
export function languageOf(id) {
  const ext = id?.split(":")[0].match(/\.(\w+)$/)?.[1];
  const name = EXTENSIONS[ext] || ext;
  return name && highlighter.registered(name) ? name : null;
}

/** The name of any part of the code. A click flies to it, selects it and opens its details. */
export function Ref({ id, children }) {
  const { act, locate, title } = useContext(Atlas);
  const at = id ? locate(id) : null;
  if (!at) return <>{children ?? (id && title(id))}</>;
  return (
    <button
      type="button"
      className="ref"
      onClick={(e) => {
        e.stopPropagation();
        act.go(at);
      }}
    >
      {children ?? title(at)}
    </button>
  );
}

function Linked({ text, ...options }) {
  const { names } = useContext(Atlas);
  return mentions(names, text, options).map((part, i) =>
    typeof part === "string" ? (
      <Fragment key={i}>{part}</Fragment>
    ) : (
      <Ref key={i} id={part.id}>
        {part.text}
      </Ref>
    ),
  );
}

function Tokens({ nodes, from, prose, still }) {
  return nodes.map((node, i) => {
    if (node.type === "text")
      return still ? (
        <Fragment key={i}>{node.value}</Fragment>
      ) : (
        <Linked key={i} text={node.value} from={from} code={!prose} />
      );
    const kind = node.properties.className?.join(" ") || "";
    return (
      <span key={i} className={kind}>
        <Tokens
          nodes={node.children}
          from={from}
          prose={prose || kind.includes("comment")}
          // Words in a string are data, except inside a ${} or {} part.
          still={kind.includes("subst") ? false : still || kind.includes("string")}
        />
      </span>
    );
  });
}

/** Highlighted text. With `plain`, words in it are data and never become links. */
export function Code({ text, language, from, inline, plain }) {
  const tokens = useMemo(
    () => (language ? highlighter.highlight(language, text).children : [{ type: "text", value: text }]),
    [text, language],
  );
  const body = (
    <code className="hljs">
      <Tokens nodes={tokens} from={from} still={plain} />
    </code>
  );
  return inline ? body : <pre tabIndex={0}>{body}</pre>;
}

/** Text about code. Names become links, and `code` or fenced blocks are highlighted. */
export function Prose({ children: text, from }) {
  const { names } = useContext(Atlas);
  if (!text) return null;
  const language = languageOf(from);
  return text.split(/(```[\s\S]*?```|`[^`\n]+`)/).map((part, i) => {
    if (part.startsWith("```") && part.length > 6) {
      const [, tag, code] = part.slice(3, -3).match(/^(?:([\w+-]*)[ \t]*\n)?([\s\S]*)$/);
      const named = tag && (highlighter.registered(tag) ? tag : languageOf("." + tag));
      return <Code key={i} text={code.replace(/\n$/, "")} language={named || language} from={from} />;
    }
    if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) {
      const word = part.slice(1, -1);
      const id = findName(names, word, { from, sure: true });
      return id ? (
        <code key={i}>
          <Ref id={id}>{word}</Ref>
        </code>
      ) : (
        <Code key={i} inline text={word} language={language} from={from} />
      );
    }
    return <Linked key={i} text={part} from={from} />;
  });
}

/** The code of one function, as it was in the snapshot on screen. Null while it loads. */
export function useSource(id, guest) {
  const { graph, project } = useContext(Atlas);
  const query = new URLSearchParams({ project, id: graph.id, node: id });
  const {value,error,retry} = useRead(id && (guest ? "/api/box/source?" : "/api/source?") + query);
  if (error || value?.reason) return {reason:error || value.reason,retry};
  return value;

}

/** The body of a function, as it was in the snapshot on screen. */
export function Source({ id, guest }) {
  const found = useSource(id, guest);
  if (!found) return <Progress>Reading source…</Progress>;
  return (
    <>
      <h3>Code</h3>
      {found.code == null ? <Progress error={found.reason} retry={found.retry} /> : <Code text={found.code} language={found.language || languageOf(id)} from={id} />}
    </>
  );
}
