/** Search ignores case and accents, so "functioneaza" finds "funcționează". */
export const plainText = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
