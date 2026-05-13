import type { ReactNode } from "react";
import { createContext, useContext } from "react";

import type { FinanceChatState } from "../hooks/useFinanceChatState";

const FinanceChatContext = createContext<FinanceChatState | null>(null);

export function FinanceChatProvider({
  value,
  children,
}: {
  value: FinanceChatState;
  children: ReactNode;
}) {
  return <FinanceChatContext.Provider value={value}>{children}</FinanceChatContext.Provider>;
}

export function useFinanceChat(): FinanceChatState {
  const ctx = useContext(FinanceChatContext);
  if (!ctx) {
    throw new Error("useFinanceChat must be used within FinanceChatProvider");
  }
  return ctx;
}
