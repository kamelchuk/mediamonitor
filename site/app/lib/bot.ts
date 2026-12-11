export const BOT = "https://t.me/mediamonitoruabot";

/** Посилання «Стежити за темою в боті»: /start t_<base64url>. Telegram дозволяє до 64 символів. */
export function botTopicLink(query: string): string {
  const bytes = new TextEncoder().encode(query.trim());
  let bin = "";
  bytes.forEach((b) => { bin += String.fromCharCode(b); });
  const b64 = btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const payload = "t_" + b64;
  return payload.length <= 64 ? `${BOT}?start=${payload}` : BOT;
}
