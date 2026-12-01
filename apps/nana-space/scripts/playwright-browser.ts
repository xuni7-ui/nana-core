import { existsSync } from "node:fs";

const systemChromium = "/usr/bin/chromium";

export const chromiumLaunchOptions = {
  executablePath:
    process.env.NANA_BROWSER_PATH ||
    (existsSync(systemChromium) ? systemChromium : undefined),
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
};
