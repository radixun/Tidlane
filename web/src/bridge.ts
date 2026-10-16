import { App, applyHostStyleVariables } from '@modelcontextprotocol/ext-apps';
import { version as APP_VERSION } from '../../plugin/webkanban/plugin.json';

export { APP_VERSION };
export const app = new App({ name: 'Tidlane', version: APP_VERSION }, {}, { autoResize: false });
function applyContext(context: ReturnType<typeof app.getHostContext>) {
  if (!context) return;
  if (context.theme) document.documentElement.dataset.theme = context.theme;
  if (context.styles?.variables) applyHostStyleVariables(context.styles.variables);
}
app.onhostcontextchanged = context => applyContext(context);
const ready = app.connect().then(() => applyContext(app.getHostContext()));
// Keep a rejected connection available to each caller without an unhandled rejection.
void ready.catch(() => {});

export async function call<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  await ready;
  const result = await app.callServerTool({ name, arguments: args });
  if (result.isError) throw new Error(result.content?.filter(c => c.type === 'text').map(c => c.text).join('\n') || 'The service could not complete the action.');
  if (!result.structuredContent) throw new Error('The service returned no data.');
  return result.structuredContent as T;
}

export async function openChat(url: string) {
  await ready;
  const result = await app.openLink({ url });
  if (result.isError) throw new Error('Cannot open this chat in Codex.');
}
