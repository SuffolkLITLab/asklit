// Evaluate a deliberately bounded subset of *actual* FEEL using bpmn-io's engine.
// Only explicitly allowed functions. Input is plain JSON; the worker has no app credentials.
import { evaluate, FeelDate, FeelTime, FeelDateTime, FeelDuration, FeelRange, parseDate, parseExpression } from "@bpmn-io/feelin";

const functions = new Set([
  "abs", "ceiling", "floor", "decimal", "round up", "round down",
  "sum", "min", "max", "count", "mean", "not", "string", "number",
]);
// Existing rules may already use these names as variable names.
const additionalFunctions = new Set([
  "string length", "starts with", "ends with", "contains", "substring", "lower case", "upper case",
  "list contains", "distinct values", "all", "any", "product", "median",
  "day of week", "month of year", "years and months duration",
]);
const allowed = new Set([
  "Expression", "ArithmeticExpression", "ArithOp", "NumericLiteral", "StringLiteral", "BooleanLiteral",
  "IfExpression", "if", "then", "else", "Comparison", "CompareOp", "Conjunction", "Disjunction",
  "and", "or", "ParenthesizedExpression", "VariableName", "Identifier", "FunctionInvocation",
  "PositionalParameters", "List", "DateTimeLiteral", "DateTimeConstructor", "date", "duration",
  "(", ")", "[", "]", "time", "AtLiteral", "SpecialFunctionName", "years", "months",
  "between", "in", "PositiveUnaryTest", "SimplePositiveUnaryTest", "Interval", "..",
  "Context", "ContextEntry", "{", "}", "Key", "Name", "PathExpression", ".", "PathName", "FilterExpression",
]);
const safeKey = /^[a-z][a-z0-9_]{0,39}$/;
const reserved = new Set([...functions, "date", "duration", "true", "false", "null", "constructor", "prototype"]);

function validate(text, context, tables) {
  if (typeof text !== "string" || text.length > 500) throw new Error("Use a FEEL expression of at most 500 characters.");
  const tree = parseExpression(text, context);
  let count = 0;
  let height = 0;
  const extensions = new Set();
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
        const name = target && text.slice(target.from, target.to);
        if (name === "fpl" || name === "lookup") {
          extensions.add(name);
          const args = node.node.getChild("PositionalParameters");
          let arity = 0;
          for (let arg = args?.firstChild; arg; arg = arg.nextSibling) arity++;
          if (Object.hasOwn(context, name)) throw new Error("Rename the variable named " + name + " to use this function.");
          if (name === "lookup") {
            const first = args?.firstChild;
            if (arity < 2 || arity > 3 || first?.name !== "StringLiteral")
              throw new Error('Use lookup("table_name", input) with an optional third default value.');
            if (!tables.has(text.slice(first.from + 1, first.to - 1)))
              throw new Error("Choose a lookup table defined in this rule.");
          } else if (arity < 1 || arity > 3)
            throw new Error("Use fpl(household_size, year, state).");
        } else if (!["VariableName", "SpecialFunctionName"].includes(target?.name) ||
            (!functions.has(name) && !additionalFunctions.has(name)) || Object.hasOwn(context, name)) {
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
      if (node.name === "DateTimeConstructor" && !["date", "time", "date and time", "duration"].includes(source)) {
        throw new Error("Use a supported date, time or duration constructor.");
      }
      if (["Key", "PathName"].includes(node.name) &&
          (!safeKey.test(source) || reserved.has(source))) {
        throw new Error("Use a simple, non-reserved variable name.");
      }
      if (node.name === "FilterExpression") {
        const index = node.node.lastChild?.prevSibling;
        if (index?.name !== "NumericLiteral" || !/^[1-9][0-9]*$/.test(text.slice(index.from, index.to)))
          throw new Error("Use a positive integer list position.");
      }
      if (node.name === "ArithOp" && !["+", "-", "*", "/"].includes(source)) {
        throw new Error("Use +, -, *, or / for arithmetic.");
      }
    },
    leave() { height--; },
  });
  return { tree, extensions };
}

function checkedValue(text, tree, context) {
  const values = new Map();
  const checkable = new Set(["ArithmeticExpression", "Comparison", "Conjunction", "Disjunction",
    "IfExpression", "FunctionInvocation", "DateTimeLiteral", "List", "Context",
    "FilterExpression", "PathExpression", "Interval"]);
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

// Bound nested structures before serializing. Repeated references to prior
// calculations can otherwise expand exponentially across a few expressions.
function checkSize(value, budget = {remaining: 128}, depth = 0) {
  if (--budget.remaining < 0 || depth > 8) throw new Error("Use a smaller list or context.");
  if (Array.isArray(value) || (value && Object.getPrototypeOf(value) === Object.prototype)) {
    for (const child of Object.values(value)) checkSize(child, budget, depth + 1);
  }
}

function typed(type, value) {
  if (type === "time" && value instanceof FeelTime) return value;
  if (type === "date_time" && value instanceof FeelDateTime) return value;
  if (value instanceof FeelDuration && type === (value.yearsMonths ? "years_months_duration" : "days_time_duration")) return value;
  if (type === "range" && value instanceof FeelRange) return value;
  if ((type === "list" && Array.isArray(value)) ||
      (type === "context" && Object.getPrototypeOf(value) === Object.prototype)) {
    checkSize(value);
    if (JSON.stringify(value).length <= 2000) return value;
    throw new Error("Use a shorter list or context.");
  }
  if (type === "number" && typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= 1e12) return value;
  if (type === "boolean" && typeof value === "boolean") return value;
  if (type === "text" && typeof value === "string" && value.trim().length && value.length <= 160) return value;
  if (type === "date" && value instanceof FeelDate && /^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value.toString())) return value;
  throw new Error("The expression did not give a valid value of the selected type.");
}

// Request only evaluated calls. Python supplies the numeric result on replay.
// The function is absent from the validation context so it cannot be read as data.
class GuidelineRequest {
  constructor(args) { this.args = args; }
}

function guidelineLookup(answers) {
  return function fpl(size, year, state) {
    if (!Number.isInteger(size) || size < 1 || size > 1e12)
      throw new Error("Enter a positive whole household size for fpl.");
    if (year !== undefined && !Number.isInteger(year))
      throw new Error("Use a whole year for fpl.");
    if (state !== undefined && (typeof state !== "string" || state.length > 160))
      throw new Error("Use a state name or abbreviation for fpl.");
    const args = [size, year ?? null, state ?? null];
    const match = answers.find(entry => entry.args.every((value, i) => value === args[i]));
    if (!match) throw new GuidelineRequest(args);
    return match.amount;
  };
}

function tableLookup(tables) {
  return function lookup(name, input, fallback) {
    if (typeof input !== "number" && typeof input !== "string")
      throw new Error("Look up a number or text value.");
    const table = tables.get(name);
    const key = String(input).trim();
    if (table.has(key)) return table.get(key);
    if (fallback !== undefined) return fallback;
    throw new Error("No matching entry in " + name + ". Add a row or supply a default.");
  };
}

let raw = "";
let current = null;
try {
  for await (const chunk of process.stdin) {
    raw += chunk;
    if (raw.length > 200000) throw new Error("The rule input is too large.");
  }
  const { tables: definitions = [], ...request } = JSON.parse(raw);
  if (JSON.stringify(request).length > 24000) throw new Error("The rule input is too large.");
  const { expressions, facts, syntaxOnly, types, guidelines = [] } = request;
  const tables = new Map(definitions.map(table =>
    [table.key, new Map(table.rows.map(row => [row.match, row.value]))]));
  if (!Array.isArray(expressions) || expressions.length > 20 || !facts || Array.isArray(facts))
    throw new Error("Invalid FEEL request.");
  const context = Object.create(null);
  for (const [key, value] of Object.entries(facts)) {
    if (!safeKey.test(key) || reserved.has(key)) throw new Error("Use a variable name that is not a FEEL keyword or function.");
    if (!["string", "boolean", "number"].includes(typeof value)) throw new Error("Use a scalar fact.");
    context[key] = !syntaxOnly && types[key] === "date" ? parseDate(value) : value;
  }
  const values = Object.create(null);
  const available = { fpl: guidelineLookup(guidelines), lookup: tableLookup(tables) };
  for (const {key, type, expression} of expressions) {
    current = key;
    if (!safeKey.test(key) || reserved.has(key) || Object.hasOwn(context, key))
      throw new Error("Use a unique variable name that is not a FEEL keyword or function.");
    const { tree, extensions } = validate(expression, context, tables);
    if (syntaxOnly) {
      context[key] = 0;
    } else {
      const scope = extensions.size ? Object.assign(Object.create(null), context) : context;
      for (const name of extensions) scope[name] = available[name];
      const value = typed(type, checkedValue(expression, tree, scope));
      context[key] = value;
      // Keep native values for later FEEL expressions and scalar traces for chat.
      values[key] = ["list", "context"].includes(type) ? JSON.stringify(value)
        : type === "range" ? value.toString() : value;
    }
  }
  process.stdout.write(JSON.stringify({ values }));
} catch (error) {
  process.stdout.write(JSON.stringify(error instanceof GuidelineRequest
    ? { guideline: error.args, key: current }
    : { error: String(error.message).slice(0, 240), key: current }));
}
