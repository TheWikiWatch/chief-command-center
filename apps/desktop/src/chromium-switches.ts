/**
 * Chromium switches the shell sets before the app is ready.
 *
 * On Windows, Chromium's native occlusion tracking (`CalculateNativeWinOcclusion`) marks a window hidden when other
 * windows cover it, or when Windows reports the display is off (a remote session's virtual screen after its power
 * timeout). It then parks the renderer: nothing is painted and the page's accessibility tree isn't kept current, so
 * screen readers and tools that read windows time out ("target_hung"). Turning the feature off keeps Chief drawing
 * while it is covered. Minimised windows and windows hidden to the tray are still throttled: `backgroundThrottling`
 * stays at its default, and `disable-renderer-backgrounding` is never added.
 *
 * Also on Windows, `disable-direct-composition`. With DirectComposition the page's pixels exist only in the GPU's
 * composition tree, so a program that captures the window the classic way (GDI, `PrintWindow` without
 * PW_RENDERFULLCONTENT, as tools that read windows in the background do) gets a black rectangle. Without it Chromium
 * draws into the window itself and every capture path sees the page. Measured on a throwaway copy (0.1.61): the
 * same frame pacing, idle CPU and memory, and the window controls and resizing draw as before.
 *
 * The page's accessibility tree needs no switch: Chromium 152 (Electron 44) answers Windows UI Automation natively and
 * builds the page's tree when a UIA client first asks, without `accessibility-support-changed`. That first answer has
 * no page yet (it comes ~0.4 s later). `UiaProvider` is no longer a feature to enable, and keeping accessibility on
 * all the time (`setAccessibilitySupportEnabled`) would cost renderer time on every change while nobody reads it.
 */

export const OCCLUSION_FEATURE = "CalculateNativeWinOcclusion";
export const NO_DIRECT_COMPOSITION = "disable-direct-composition";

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

type CommandLine = {
  getSwitchValue(name: string): string;
  hasSwitch(name: string): boolean;
  appendSwitch(name: string, value?: string): void;
};

/** Applies the switches to Electron's command line (main.ts, before `app.whenReady`). True when one was set. */
export function applyChromiumSwitches(commandLine: CommandLine, platform: NodeJS.Platform = process.platform): boolean {
  if (platform !== "win32") return false;
  let set = false;
  const value = disableFeaturesValue(platform, commandLine.getSwitchValue("disable-features"));
  if (value !== null) {
    commandLine.appendSwitch("disable-features", value);
    set = true;
  }
  if (!commandLine.hasSwitch(NO_DIRECT_COMPOSITION)) {
    commandLine.appendSwitch(NO_DIRECT_COMPOSITION);
    set = true;
  }
  return set;
}
