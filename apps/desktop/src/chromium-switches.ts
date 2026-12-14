/**
 * Chromium switches the shell sets before the app is ready.
 *
 * On Windows, Chromium's native occlusion tracking (`CalculateNativeWinOcclusion`) marks a window hidden when other
 * windows cover it, or when Windows reports the display is off (a remote session's virtual screen after its power
 * timeout). It then parks the renderer: nothing is painted and the page's accessibility tree isn't kept current, so
 * screen readers and tools that read windows time out ("target_hung"). Turning the feature off keeps Chief drawing
 * while it is covered. Minimised windows and windows hidden to the tray are still throttled: `backgroundThrottling`
 * stays at its default, and `disable-renderer-backgrounding` is never added.
 */

export const OCCLUSION_FEATURE = "CalculateNativeWinOcclusion";

/**
 * The `disable-features` value to set on this platform, or null to leave it alone. Merges with a value something
 * else already set (a feature list is comma-separated; setting the switch again replaces it).
 */
export function disableFeaturesValue(platform: NodeJS.Platform, current: string): string | null {
  if (platform !== "win32") return null;
  const features = current
    .split(",")
    .map((f) => f.trim())
    .filter(Boolean);
  if (features.includes(OCCLUSION_FEATURE)) return null;
  return [...features, OCCLUSION_FEATURE].join(",");
}

type CommandLine = { getSwitchValue(name: string): string; appendSwitch(name: string, value?: string): void };

/** Applies the switches to Electron's command line (main.ts, before `app.whenReady`). True when one was set. */
export function applyChromiumSwitches(commandLine: CommandLine, platform: NodeJS.Platform = process.platform): boolean {
  const value = disableFeaturesValue(platform, commandLine.getSwitchValue("disable-features"));
  if (value === null) return false;
  commandLine.appendSwitch("disable-features", value);
  return true;
}
