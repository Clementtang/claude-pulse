// JSON for an inline <script> block. JSON.stringify leaves "<" alone, so a
// headline containing "</script>" would close the block and run as HTML.
export function inlineJson(value) {
  return JSON.stringify(value).replaceAll("<", "\\u003c");
}
