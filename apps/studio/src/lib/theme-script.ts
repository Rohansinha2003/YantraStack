/** Runs before the first paint, so the page never flashes in the wrong theme. */
export const THEME_SCRIPT = `try{var t=localStorage.getItem("yantra.theme")||"system";document.documentElement.dataset.theme=t==="dark"||t==="system"&&matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"}catch(e){document.documentElement.dataset.theme="light"}`;
