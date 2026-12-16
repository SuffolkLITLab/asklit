// Evaluate a deliberately bounded subset of *actual* FEEL using bpmn-io's engine.
// No custom functions. Input is plain JSON; the worker has no app credentials.
import { evaluate, FeelDate, parseDate, parseExpression } from "@bpmn-io/feelin";

const functions = new Set([
  "abs", "ceiling", "floor", "decimal", "round up", "round down",
  "sum", "min", "max", "count", "mean", "not", "string", "number",
]);
const allowed = new Set([
  "Expression", "ArithmeticExpression", "ArithOp", "NumericLiteral", "StringLiteral", "BooleanLiteral",
  "IfExpression", "if", "then", "else", "Comparison", "CompareOp", "Conjunction", "Disjunction",
  "and", "or", "ParenthesizedExpression", "VariableName", "Identifier", "FunctionInvocation",
  "PositionalParameters", "List", "DateTimeLiteral", "DateTimeConstructor", "date", "duration",
  "(", ")", "[", "]",
]);
const safeKey = /^[a-z][a-z0-9_]{0,39}$/;
const reserved = new Set([...functions, "date", "duration", "true", "false", "null", "constructor", "prototype"]);

function validate(text, context) {
  if (typeof text !== "string" || text.length > 500) throw new Error("Use a FEEL expression of at most 500 characters.");
  const tree = parseExpression(text, context);
  let count = 0;
  let height = 0;
  tree.iterate({
    enter(node) {
      count++;
      height++;
      if (count > 140 || height > 24)
        throw new Error("This FEEL expression is too large or deeply nested.");
      if (node.type.isError) throw new Error("Check the FEEL syntax.");
      if (!allowed.has(node.name))
        throw new Error("This FEEL feature is not supported in AskLIT yet.");
      const source = text.slice(node.from, node.to);
      if (node.name === "NumericLiteral" &&
          (!/^-?\d+(?:\.\d+)?$/.test(source) || !Number.isFinite(Number(source)) ||
           Math.abs(Number(source)) > 1e12 || source.length > 22)) {
        throw new Error("Use a bounded decimal literal, without exponent notation.");
      }
      if (node.name === "FunctionInvocation") {
        const target = node.node.firstChild;
        if (target?.name !== "VariableName" || !functions.has(text.slice(target.from, target.to))) {
          throw new Error("Use one of the supported, deterministic FEEL functions.");
        }
      }
      if (node.name === "VariableName") {
        const target = node.node.parent?.name === "FunctionInvocation" &&
          node.node.parent.firstChild?.from === node.from;
        if (!target && !Object.hasOwn(context, source)) {
          throw new Error(`Unknown fact: ${source}.`);
        }
      }
      if (node.name === "DateTimeConstructor" && !["date", "duration"].includes(source)) {
        throw new Error("Use date() or duration() for date arithmetic.");
      }
      if (node.name === "ArithOp" && !["+", "-", "*", "/"].includes(source)) {
        throw new Error("Use +, -, *, or / for arithmetic.");
      }
    },
    leave() { height--; },
  });
  return tree;
}

function checkedValue(text, tree, context) {
  const values = new Map();
  const checkable = new Set(["ArithmeticExpression", "Comparison", "Conjunction", "Disjunction",
    "IfExpression", "FunctionInvocation", "DateTimeLiteral", "List"]);
  const children = (node) => {
    const list = [];
    for (let child = node.firstChild; child; child = child.nextSibling) list.push(child);
    return list;
  };

  function read(node) {
    const key = `${node.from}:${node.to}`;
    if (!values.has(key)) {
      const result = evaluate(text.slice(node.from, node.to), context);
      if (result.warnings?.length || result.value == null ||
          (typeof result.value === "number" && (!Number.isFinite(result.value) || Math.abs(result.value) > 1e12))) {
        throw new Error("The expression could not calculate a valid result from these facts.");
      }
      values.set(key, result.value);
    }
    return values.get(key);
  }

  function walk(node) {
    const nodes = children(node);
    if (node.name === "IfExpression") {
      const condition = nodes[1];
      walk(condition);
      const test = read(condition);
      if (typeof test !== "boolean") throw new Error("A FEEL if condition must be true or false.");
      walk(nodes[test ? 3 : 5]);
    } else if (node.name === "Conjunction" || node.name === "Disjunction") {
      walk(nodes[0]);
      const left = read(nodes[0]);
      if (typeof left !== "boolean") throw new Error("FEEL and/or inputs must be true or false.");
      if ((node.name === "Conjunction" && left) || (node.name === "Disjunction" && !left)) {
        walk(nodes[2]);
        if (typeof read(nodes[2]) !== "boolean") throw new Error("FEEL and/or inputs must be true or false.");
      }
    } else {
      for (const child of nodes) walk(child);
    }
    // The underlying engine may swallow null in a comparison or conditional.
    // Inspect evaluated intermediates using FEEL itself, not a second evaluator.
    if (checkable.has(node.name)) read(node);
  }
  walk(tree.topNode);
  return read(tree.topNode);
}

function typed(type, value) {
  if (type === "number" && typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= 1e12) return value;
  if (type === "boolean" && typeof value === "boolean") return value;
  if (type === "text" && typeof value === "string" && value.trim().length && value.length <= 160) return value;
  if (type === "date" && value instanceof FeelDate && /^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value.toString())) return value;
  throw new Error("The expression did not give a valid value of the selected type.");
}

let raw = "";
let current = null;
try {
  for await (const chunk of process.stdin) {
    raw += chunk;
    if (raw.length > 24000) throw new Error("The rule input is too large.");
  }
  const { expressions, facts, syntaxOnly, types } = JSON.parse(raw);
  if (!Array.isArray(expressions) || expressions.length > 8 || !facts || Array.isArray(facts))
    throw new Error("Invalid FEEL request.");
  const context = Object.create(null);
  for (const [key, value] of Object.entries(facts)) {
    if (!safeKey.test(key) || reserved.has(key)) throw new Error("Use a fact ID that is not a FEEL keyword or function.");
    if (!["string", "boolean", "number"].includes(typeof value)) throw new Error("Use a scalar fact.");
    context[key] = !syntaxOnly && types[key] === "date" ? parseDate(value) : value;
  }
  const values = Object.create(null);
  for (const {key, type, expression} of expressions) {
    current = key;
    if (!safeKey.test(key) || reserved.has(key) || Object.hasOwn(context, key))
      throw new Error("Use a unique fact ID that is not a FEEL keyword or function.");
    const tree = validate(expression, context);
    if (syntaxOnly) {
      context[key] = 0;
    } else {
      context[key] = values[key] = typed(type, checkedValue(expression, tree, context));
    }
  }
  process.stdout.write(JSON.stringify({ values }));
} catch (error) {
  process.stdout.write(JSON.stringify({error: String(error.message).slice(0, 240), key: current}));
}
