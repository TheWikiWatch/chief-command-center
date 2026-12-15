"use client";

import { BotFace, faceProps } from "@/components/bot-face";
import { UserPlusIcon } from "@/components/icons";
import type { NewHelperProbation, NewHelperRow, RoleSkillStatus } from "@/lib/fleet-health";
import type { Person } from "@/lib/types";
import { day, displayDesk } from "@/components/fleet-health";
import { Section } from "@/components/fleet-health/parts";

/* Fleet Health → recently minted helpers: probation state, first-job timing, rework, and role-skill load status. */

const PROBATION: Record<string, { label: string; tone: string }> = {
  passed: { label: "Passed", tone: "bg-ok/15 text-ok" },
  "needs work": { label: "Needs work", tone: "bg-warn/15 text-warn" },
  pending: { label: "First job pending", tone: "bg-fill-2 text-fg-2" },
};

function probationBadge(status: NewHelperProbation) {
  return PROBATION[status] || { label: status || "First job pending", tone: "bg-fill-2 text-fg-2" };
}

function ageText(days: number) {
  if (days <= 0) return "today";
  return days === 1 ? "1 day old" : `${days} days old`;
}

function roleSkillView(rs: RoleSkillStatus) {
  if (!rs.present) {
    return { label: "missing", tone: "border-danger/30 bg-danger/10 text-danger" };
  }
  if (rs.loaded) {
    return { label: "loaded", tone: "border-ok/30 bg-ok/10 text-ok" };
  }
  return { label: "not loaded yet", tone: "border-line-2 bg-fill-1 text-fg-2" };
}

export function NewHelpers({ helpers, byId }: { helpers: NewHelperRow[] | undefined; byId: Map<string, Person> }) {
  if (!helpers?.length) return null;
  return (
    <Section title="New helpers" count={helpers.length} hint="Probation and role skills">
      <ul className="overflow-hidden rounded-card border border-line bg-card">
        {helpers.map((h) => (
          <NewHelperItem key={h.desk} helper={h} person={byId.get(h.desk)} />
        ))}
      </ul>
    </Section>
  );
}

function NewHelperItem({ helper: h, person }: { helper: NewHelperRow; person?: Person }) {
  const badge = probationBadge(h.probation);
  const name = person ? displayDesk(h.desk, person) : h.name || h.desk;
  return (
    <li className="border-b border-line px-3 py-3 last:border-b-0">
      <div className="flex items-start gap-3">
        {person ? (
          <BotFace {...faceProps(person)} size={34} still />
        ) : (
          <span className="grid size-[34px] shrink-0 place-items-center rounded-full bg-fill-2 text-fg-3">
            <UserPlusIcon size={16} />
          </span>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="truncate text-body font-semibold text-fg">{name}</span>
            {h.roleType ? <span className="truncate text-caption text-fg-3">{h.roleType}</span> : null}
            <span className={`ml-auto shrink-0 rounded-full px-2 py-0.5 text-caption font-medium ${badge.tone}`}>
              {badge.label}
            </span>
          </div>
          <p className="mt-0.5 text-caption text-fg-3">
            {h.bornAt ? `Born ${day(h.bornAt)} · ` : ""}
            {ageText(h.days)}
            {h.daysToFirstDone != null ? ` · first done in ${h.daysToFirstDone}d` : ""}
            {h.rework > 0 ? <span className="text-warn"> · {h.rework} rework</span> : null}
          </p>
          {h.roleSkills.length ? (
            <ul className="mt-2 flex flex-wrap gap-1.5" aria-label={`${name} role skills`}>
              {h.roleSkills.map((rs) => {
                const view = roleSkillView(rs);
                return (
                  <li
                    key={rs.skill}
                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-caption ${view.tone}`}
                    title={`${rs.skill}: ${view.label}${rs.pinned ? " · pinned" : ""}`}
                  >
                    <span className="font-mono">{rs.skill}</span>
                    <span>· {view.label}</span>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </div>
      </div>
    </li>
  );
}
