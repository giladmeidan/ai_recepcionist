"use client";

import { useState } from "react";

// The frame of a business's pages keeps what it last showed (T360). The layout reads the business again at every redraw,
// and "שיחות" redraws by itself: one read that fails must not take the screen, a half-written reply with it, away. The
// failed state is shown only when there was nothing before it for this business. A 404 and a sign-in redirect never reach
// here: the server answers them itself.
export function BusinessFrame({
  businessId,
  tree,
  failed,
}: {
  businessId: string;
  // The page in its sidebar, or null when the business could not be read this time.
  tree: React.ReactElement | null;
  failed?: React.ReactElement;
}) {
  const [held, setHeld] = useState({ businessId, tree });
  if (tree !== null && (held.tree !== tree || held.businessId !== businessId)) {
    setHeld({ businessId, tree });
  }
  return tree ?? (held.businessId === businessId ? held.tree : null) ?? failed;
}
