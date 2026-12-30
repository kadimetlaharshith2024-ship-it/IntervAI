import React, { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAYS_PER_WEEK = 7;

function formatIsoDate(dateObj) {
  const year = dateObj.getFullYear();
  const month = String(dateObj.getMonth() + 1).padStart(2, '0');
  const day = String(dateObj.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function getCellStyle(entry) {
  if (!entry) {
    return {
      className: 'bg-[#161F30] border-white/[0.04]',
      label: 'No activity',
      level: 0,
    };
  }
  if (entry.activity_type === 'PROTECTED') {
    return {
      className: 'bg-violet-500/70 border-violet-400/50',
      label: `Streak protected (Day ${entry.streak_day_number})`,
      level: 2,
    };
  }
  const exp = Math.max(0, Number(entry.exp_delta || 0));
  if (exp >= 35) {
    return {
      className: 'bg-[#22D3EE] border-cyan-200/70 shadow-[0_0_8px_rgba(34,211,238,0.4)]',
      label: `Completed • +${exp} XP (Streak Day ${entry.streak_day_number})`,
      level: 4,
    };
  }
  if (exp >= 20) {
    return {
      className: 'bg-[#06B6D4] border-cyan-300/50',
      label: `Completed • +${exp} XP (Streak Day ${entry.streak_day_number})`,
      level: 3,
    };
  }
  if (exp >= 10) {
    return {
      className: 'bg-[#0284C7] border-sky-400/40',
      label: `Completed • +${exp} XP (Streak Day ${entry.streak_day_number})`,
      level: 2,
    };
  }
  return {
    className: 'bg-[#0E4A6E] border-sky-600/40',
    label: `Completed (Streak Day ${entry.streak_day_number})`,
    level: 1,
  };
}

export default function LearningContributionHeatmap({ dailyActivity = [] }) {
  const currentYear = useMemo(() => new Date().getFullYear(), []);
  const [selectedYear, setSelectedYear] = useState(currentYear);
  const [hoveredCell, setHoveredCell] = useState(null);

  const activityByDate = useMemo(() => {
    const map = new Map();
    for (const row of dailyActivity) {
      if (row?.activity_local_date) {
        map.set(String(row.activity_local_date).slice(0, 10), row);
      }
    }
    return map;
  }, [dailyActivity]);

  // Allow switching to any year with recorded activity, plus the current and next calendar year
  const minYear = useMemo(() => {
    let earliest = currentYear;
    for (const row of dailyActivity) {
      const y = Number(String(row?.activity_local_date || '').slice(0, 4));
      if (Number.isInteger(y) && y >= 2000 && y < earliest) {
        earliest = y;
      }
    }
    return earliest;
  }, [dailyActivity, currentYear]);
  const maxYear = currentYear + 1;

  const { weeks, monthLabels, totalContributions } = useMemo(() => {
    const yearStart = new Date(selectedYear, 0, 1);
    const yearEnd = new Date(selectedYear, 11, 31);

    // Pad to full Sunday-Saturday weeks while only rendering cells inside selectedYear
    const gridStart = new Date(yearStart);
    gridStart.setDate(yearStart.getDate() - yearStart.getDay());

    const gridEnd = new Date(yearEnd);
    gridEnd.setDate(yearEnd.getDate() + (6 - yearEnd.getDay()));

    const builtWeeks = [];
    const seenMonths = new Set();
    const labels = [];
    let count = 0;

    const cursor = new Date(gridStart);
    let weekIndex = 0;

    while (cursor <= gridEnd) {
      const days = [];
      for (let d = 0; d < DAYS_PER_WEEK; d += 1) {
        const current = new Date(cursor);
        const inYear = current.getFullYear() === selectedYear;
        const iso = formatIsoDate(current);
        const entry = inYear ? activityByDate.get(iso) || null : null;

        if (inYear && entry) count += 1;

        if (inYear && !seenMonths.has(current.getMonth())) {
          seenMonths.add(current.getMonth());
          labels.push({
            month: MONTHS[current.getMonth()],
            weekIndex,
          });
        }

        days.push({
          iso,
          inYear,
          dateLabel: current.toLocaleDateString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
          }),
          entry,
        });

        cursor.setDate(cursor.getDate() + 1);
      }
      builtWeeks.push(days);
      weekIndex += 1;
    }

    return { weeks: builtWeeks, monthLabels: labels, totalContributions: count };
  }, [activityByDate, selectedYear]);

  const monthLabelByWeek = useMemo(() => {
    const map = new Map();
    for (const item of monthLabels) {
      map.set(item.weekIndex, item.month);
    }
    return map;
  }, [monthLabels]);

  return (
    <section
      data-testid="learning-contribution-heatmap"
      className="rounded-2xl bg-[#0F172A]/80 backdrop-blur-xl border border-slate-700/60 shadow-[0_12px_36px_rgba(2,6,23,0.5)] p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              Learning Contribution Heatmap
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {totalContributions} {totalContributions === 1 ? 'active day' : 'active days'} in {selectedYear}
            </p>
          </div>

          <div
            data-testid="heatmap-year-selector"
            className="inline-flex items-center gap-1 rounded-lg bg-slate-900/90 border border-slate-700/70 p-0.5"
          >
            <button
              type="button"
              disabled={selectedYear <= minYear}
              onClick={() => setSelectedYear((y) => y - 1)}
              aria-label="Previous year"
              className="p-1 rounded-md text-slate-400 hover:text-white hover:bg-slate-800 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
            </button>
            <span
              data-testid="heatmap-selected-year"
              className="px-2 text-xs font-semibold text-cyan-300 tabular-nums"
            >
              {selectedYear}
            </span>
            <button
              type="button"
              disabled={selectedYear >= maxYear}
              onClick={() => setSelectedYear((y) => y + 1)}
              aria-label="Next year"
              className="p-1 rounded-md text-slate-400 hover:text-white hover:bg-slate-800 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
            >
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {hoveredCell ? (
          <div className="px-2.5 py-1 rounded-lg bg-slate-900/90 border border-cyan-500/30 text-[11px] font-medium text-slate-200">
            <span className="text-cyan-300 font-semibold">{hoveredCell.dateLabel}</span>
            <span className="text-slate-400"> — {hoveredCell.label}</span>
          </div>
        ) : (
          <div className="text-[11px] text-slate-500">
            Hover a square to inspect daily streak activity
          </div>
        )}
      </div>

      {/* Scroll-safe Calendar-Year Grid */}
      <div className="overflow-x-auto pb-1">
        <div className="inline-block min-w-full">
          {/* Month Labels Row aligned to the first week of each month */}
          <div className="flex items-center pl-9 mb-1.5">
            <div className="flex gap-[3px] flex-1 justify-between">
              {weeks.map((_, wIdx) => (
                <div
                  key={`month-col-${wIdx}`}
                  className="w-[12px] text-[10px] font-medium text-slate-400 overflow-visible whitespace-nowrap"
                >
                  {monthLabelByWeek.get(wIdx) || ''}
                </div>
              ))}
            </div>
          </div>

          <div className="flex items-start gap-2">
            {/* Day Labels Column (Mon, Wed, Fri) */}
            <div className="flex flex-col justify-between text-[10px] font-medium text-slate-400 w-7 h-[106px] py-[2px] flex-shrink-0">
              <span className="opacity-0">Sun</span>
              <span>Mon</span>
              <span className="opacity-0">Tue</span>
              <span>Wed</span>
              <span className="opacity-0">Thu</span>
              <span>Fri</span>
              <span className="opacity-0">Sat</span>
            </div>

            {/* Full Calendar-Year Week Matrix */}
            <div className="flex gap-[3px] flex-1 justify-between">
              {weeks.map((week, wIdx) => (
                <div key={`week-${selectedYear}-${wIdx}`} className="flex flex-col gap-[3px]">
                  {week.map((day) => {
                    if (!day.inYear) {
                      return (
                        <span
                          key={`spacer-${day.iso}`}
                          aria-hidden="true"
                          className="w-[12px] h-[12px] invisible"
                        />
                      );
                    }

                    const style = getCellStyle(day.entry);
                    return (
                      <button
                        key={day.iso}
                        type="button"
                        onMouseEnter={() =>
                          setHoveredCell({
                            dateLabel: day.dateLabel,
                            label: style.label,
                          })
                        }
                        onMouseLeave={() => setHoveredCell(null)}
                        onFocus={() =>
                          setHoveredCell({
                            dateLabel: day.dateLabel,
                            label: style.label,
                          })
                        }
                        onBlur={() => setHoveredCell(null)}
                        aria-label={`${day.dateLabel}: ${style.label}`}
                        className={`w-[12px] h-[12px] rounded-[3px] border transition-transform duration-150 hover:scale-125 focus:outline-none focus:ring-1 focus:ring-cyan-400 ${style.className}`}
                      />
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Footer: Learn link + Less/More Legend */}
      <div className="mt-3 pt-3 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
        <span>Learn how we count contributions</span>
        <div className="flex items-center gap-1.5">
          <span>Less</span>
          <span className="w-[11px] h-[11px] rounded-[2px] bg-[#161F30] border border-white/[0.06]" />
          <span className="w-[11px] h-[11px] rounded-[2px] bg-[#0E4A6E] border border-sky-600/40" />
          <span className="w-[11px] h-[11px] rounded-[2px] bg-[#0284C7] border border-sky-400/40" />
          <span className="w-[11px] h-[11px] rounded-[2px] bg-[#06B6D4] border border-cyan-300/50" />
          <span className="w-[11px] h-[11px] rounded-[2px] bg-[#22D3EE] border border-cyan-200/70" />
          <span>More</span>
        </div>
      </div>
    </section>
  );
}
