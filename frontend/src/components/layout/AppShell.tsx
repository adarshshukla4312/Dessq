import * as React from "react";
import { MessageSquare, Ticket } from "lucide-react";
import { DessqLogo } from "@/components/brand/DessqLogo";
import { cn } from "@/lib/utils";

export type AppView = "chat" | "tickets";

const NAV_ITEMS: readonly {
  id: AppView;
  label: string;
  Icon: typeof MessageSquare;
}[] = [
  { id: "chat", label: "Chat", Icon: MessageSquare },
  { id: "tickets", label: "Tickets", Icon: Ticket },
];

export function AppShell({
  activeView,
  onNavigate,
  children,
}: {
  activeView: AppView;
  onNavigate: (view: AppView) => void;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-h-[100dvh] flex-col bg-canvas text-ink">
      <header className="sticky top-0 z-30 border-b border-hairline bg-canvas/92 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-[1200px] items-center justify-between gap-3 px-4 sm:px-6">
          <button
            type="button"
            onClick={() => onNavigate("chat")}
            aria-label="Dessq home"
            className="inline-flex shrink-0 cursor-pointer items-center rounded-[8px] py-1 outline-none transition-opacity hover:opacity-85"
          >
            <DessqLogo
              variant="horizontal"
              tone="dark"
              size={22}
              className="sm:hidden"
              title="Dessq"
            />
            <DessqLogo
              variant="horizontal"
              tone="dark"
              size={24}
              className="hidden sm:block"
              title="Dessq"
            />
          </button>

          <nav
            aria-label="Primary navigation"
            className="inline-flex shrink-0 items-center gap-0.5 rounded-full border border-hairline bg-surface-card p-1"
          >
            {NAV_ITEMS.map(({ id, label, Icon }) => {
              const active = activeView === id;
              return (
                <button
                  key={id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => onNavigate(id)}
                  className={cn(
                    "inline-flex h-8 cursor-pointer select-none items-center gap-1.5 rounded-full px-3 font-sans text-[13px] font-medium leading-none transition-[background-color,color] duration-150 sm:px-3.5 sm:text-[13.5px]",
                    active
                      ? "bg-surface-strong text-ink"
                      : "text-body hover:text-ink"
                  )}
                >
                  <Icon
                    aria-hidden="true"
                    strokeWidth={1.5}
                    className="hidden size-3.5 shrink-0 sm:inline"
                  />
                  <span>{label}</span>
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="flex-1">{children}</main>
    </div>
  );
}
