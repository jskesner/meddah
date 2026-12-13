/// <reference types="vite/client" />

declare module "*.cjs" {
  const mod: {
    buildServeArgs: (options?: Record<string, unknown>) => {
      args: string[];
      host: string;
      port: number;
      serverMode: string;
      aiProvider: string;
      dataDir: string;
      launchMode: string;
    };
    resolvePythonBinary: (repoRoot: string, env?: Record<string, string | undefined>) => string;
    ensureLocalAdminToken: (dataDir: string) => string;
  };
  export default mod;
}
