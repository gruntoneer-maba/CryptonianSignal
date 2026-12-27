/** The title of a card that can be tapped anywhere. The mark stays with the last word. */
export const Opens = ({ to, children }: { to: string; children: string }) => <a href={"#/" + to}>{children}<i aria-hidden="true">{"\u00a0›"}</i></a>;
