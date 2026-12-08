import { registerHooks } from "node:module";
const stub = "export const env = {}; export class WorkerEntrypoint {}; export class DurableObject {}; export class WorkflowEntrypoint {}; export default {};";
registerHooks({
  resolve(spec, ctx, next) { return spec.startsWith("cloudflare:") ? { url: "data:text/javascript," + encodeURIComponent(stub), shortCircuit: true } : next(spec, ctx); },
});
