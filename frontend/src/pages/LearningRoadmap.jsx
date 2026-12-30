import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Backpack, BrainCircuit, Flame, Lock, RefreshCw, ShieldCheck, Sparkles, Star } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
  getLearningHistory,
  getLearningPeers,
  getLearningPlan,
  getTodayLearningTask,
  isAbortError,
  refillBrokenStreak,
} from '../api/learning';
import SagaMap from '../components/learning/SagaMap';
import ChunkyLevelModal from '../components/learning/ChunkyLevelModal';
import GamificationDrawer from '../components/learning/GamificationDrawer';

const EMPTY_PREVIEW_DAYS = 5;
const POLL_INTERVAL_MS = 4000;
const EVENT_DEBOUNCE_MS = 800;

function computeInitials(fullName) {
  if (!fullName) return 'ME';
  const parts = fullName.trim().split(/\s+/);
  const letters = parts
    .map((p) => p[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
  return letters || 'ME';
}

export default function LearningRoadmap() {
  const { user } = useAuth();
  const [todayData, setTodayData] = useState(null);
  const [planData, setPlanData] = useState(null);
  const [historyData, setHistoryData] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [peersData, setPeersData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedNode, setSelectedNode] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [refilling, setRefilling] = useState(false);
  const [bannerMessage, setBannerMessage] = useState(null);

  const isMountedRef = useRef(true);
  const coreInFlightRef = useRef(false);
  const peersInFlightRef = useRef(false);
  const historyInFlightRef = useRef(false);
  const historyLoadedRef = useRef(false);
  const requestSeqRef = useRef(0);
  const lastEventSyncRef = useRef(0);
  const wasPendingRef = useRef(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const loadPeers = useCallback(async (signal) => {
    if (peersInFlightRef.current && !signal) return;
    peersInFlightRef.current = true;
    try {
      const peers = await getLearningPeers(signal);
      if (isMountedRef.current && !signal?.aborted && peers) {
        setPeersData(peers);
      }
    } catch (err) {
      if (!isAbortError(err)) {
        // Non-fatal: roadmap renders normally without peer pins
      }
    } finally {
      if (!signal?.aborted) {
        peersInFlightRef.current = false;
      }
    }
  }, []);

  const loadHistory = useCallback(async ({ force = false, signal } = {}) => {
    if (historyInFlightRef.current && !signal) return;
    if (!force && historyLoadedRef.current) return;

    historyInFlightRef.current = true;
    if (isMountedRef.current) setHistoryLoading(true);
    try {
      const history = await getLearningHistory(signal);
      if (isMountedRef.current && !signal?.aborted && history) {
        setHistoryData(history);
        historyLoadedRef.current = true;
      }
    } catch (err) {
      if (!isAbortError(err)) {
        // Non-fatal: drawer shows empty state cleanly if offline
      }
    } finally {
      if (!signal?.aborted) {
        historyInFlightRef.current = false;
        if (isMountedRef.current) setHistoryLoading(false);
      }
    }
  }, []);

  const loadRoadmapData = useCallback(
    async (signal, { silent = false } = {}) => {
      if (coreInFlightRef.current && !signal) return;
      coreInFlightRef.current = true;
      const seq = ++requestSeqRef.current;

      if (!silent && isMountedRef.current) {
        setLoading(true);
      }

      try {
        // Fetch plan and today first so the map renders without waiting on secondary endpoints
        const [todayResult, planResult] = await Promise.allSettled([
          getTodayLearningTask(signal),
          getLearningPlan(signal),
        ]);

        if (!isMountedRef.current || signal?.aborted || seq !== requestSeqRef.current) return;

        if (todayResult.status === 'fulfilled' && todayResult.value) {
          setTodayData(todayResult.value);
        }
        if (planResult.status === 'fulfilled' && planResult.value) {
          setPlanData(planResult.value);
        }

        const nextPending = Boolean(
          (todayResult.status === 'fulfilled' &&
            (todayResult.value?.evaluation_in_progress ||
              todayResult.value?.content_generating ||
              todayResult.value?.allocation_pending)) ||
            (planResult.status === 'fulfilled' &&
              (planResult.value?.evaluation_in_progress ||
                planResult.value?.content_generating ||
                planResult.value?.allocation_pending))
        );

        // Once evaluation/allocation finishes, refresh peers silently too
        if (wasPendingRef.current && !nextPending) {
          loadPeers(signal);
        }
        wasPendingRef.current = nextPending;
      } finally {
        if (!signal?.aborted && seq === requestSeqRef.current) {
          coreInFlightRef.current = false;
          if (isMountedRef.current) {
            setLoading(false);
          }
        }
      }
    },
    [loadPeers]
  );

  // Initial load: reset in-flight flags in cleanup so React StrictMode remount loads cleanly
  useEffect(() => {
    const controller = new AbortController();
    loadRoadmapData(controller.signal);
    loadPeers(controller.signal);
    return () => {
      controller.abort();
      coreInFlightRef.current = false;
      peersInFlightRef.current = false;
    };
  }, [loadRoadmapData, loadPeers]);

  // Lazy load history only when the Bag drawer opens
  useEffect(() => {
    if (!drawerOpen) return undefined;
    const controller = new AbortController();
    loadHistory({ signal: controller.signal });
    return () => {
      controller.abort();
      historyInFlightRef.current = false;
    };
  }, [drawerOpen, loadHistory]);

  const evaluationInProgress = Boolean(
    todayData?.evaluation_in_progress || planData?.evaluation_in_progress
  );
  const contentGenerating = Boolean(
    todayData?.content_generating || planData?.content_generating
  );
  const allocationPending = Boolean(
    todayData?.allocation_pending || planData?.allocation_pending
  );
  const isSyncPending = Boolean(
    evaluationInProgress || contentGenerating || allocationPending
  );

  // Only refresh on focus/visibility return when genuine background processing is active
  useEffect(() => {
    if (!isSyncPending) return undefined;

    const triggerRefresh = () => {
      if (document.visibilityState === 'hidden') return;
      const now = Date.now();
      if (now - lastEventSyncRef.current < EVENT_DEBOUNCE_MS) return;
      lastEventSyncRef.current = now;
      loadRoadmapData(undefined, { silent: true });
    };

    window.addEventListener('focus', triggerRefresh);
    document.addEventListener('visibilitychange', triggerRefresh);
    return () => {
      window.removeEventListener('focus', triggerRefresh);
      document.removeEventListener('visibilitychange', triggerRefresh);
    };
  }, [isSyncPending, loadRoadmapData]);

  // Conditional polling ONLY while interview evaluation, content generation, or allocation is pending
  useEffect(() => {
    if (!isSyncPending) return undefined;

    let timerId = null;
    const startPolling = () => {
      if (timerId !== null || document.visibilityState === 'hidden') return;
      timerId = window.setInterval(() => {
        if (document.visibilityState === 'visible') {
          loadRoadmapData(undefined, { silent: true });
        }
      }, POLL_INTERVAL_MS);
    };
    const stopPolling = () => {
      if (timerId !== null) {
        window.clearInterval(timerId);
        timerId = null;
      }
    };
    const handleVisibility = () => {
      if (document.visibilityState === 'hidden') {
        stopPolling();
      } else {
        startPolling();
      }
    };

    startPolling();
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      stopPolling();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [isSyncPending, loadRoadmapData]);

  // Build Day 1..displayedDays strictly by permanent assigned_day (1 task per day)
  const roadmapNodes = useMemo(() => {
    const completedList = [...(planData?.completed_recent || [])];
    const pendingList = [...(planData?.pending_tasks || [])];

    const byDay = new Map();
    let maxAssignedDay = 0;

    for (const task of completedList) {
      if (task.assigned_day != null) {
        byDay.set(task.assigned_day, { state: 'COMPLETED', task });
        if (task.assigned_day > maxAssignedDay) maxAssignedDay = task.assigned_day;
      }
    }

    // Track first pending task (lowest day / queue position) as CURRENT
    const sortedPending = [...pendingList].sort((a, b) => {
      const da = a.assigned_day ?? Number.MAX_SAFE_INTEGER;
      const db = b.assigned_day ?? Number.MAX_SAFE_INTEGER;
      if (da !== db) return da - db;
      return (a.queue_position ?? 0) - (b.queue_position ?? 0);
    });

    const hasExplicitDays =
      completedList.some((t) => t.assigned_day != null) ||
      pendingList.some((t) => t.assigned_day != null);

    if (hasExplicitDays) {
      sortedPending.forEach((task, idx) => {
        if (task.assigned_day != null && !byDay.has(task.assigned_day)) {
          byDay.set(task.assigned_day, {
            state: idx === 0 ? 'CURRENT' : 'LOCKED_ALLOCATED',
            task,
          });
          if (task.assigned_day > maxAssignedDay) maxAssignedDay = task.assigned_day;
        }
      });
    } else {
      // Legacy fallback for fixtures without assigned_day
      const completedAsc = [...completedList].reverse();
      let cursor = 1;
      for (const task of completedAsc) {
        byDay.set(cursor, { state: 'COMPLETED', task });
        cursor += 1;
      }
      sortedPending.forEach((task, idx) => {
        byDay.set(cursor, {
          state: idx === 0 ? 'CURRENT' : 'LOCKED_ALLOCATED',
          task,
        });
        cursor += 1;
      });
      maxAssignedDay = cursor - 1;
    }

    const totalAllocated = byDay.size;
    const serverDisplayedDays = planData?.displayed_days || todayData?.displayed_days || 100;
    const nodeCount =
      totalAllocated > 0 ? Math.max(serverDisplayedDays, maxAssignedDay) : EMPTY_PREVIEW_DAYS;

    return Array.from({ length: nodeCount }, (_, i) => {
      const day = i + 1;
      const entry = byDay.get(day);
      if (entry) {
        return {
          day,
          isBoss: day % 5 === 0,
          state: entry.state,
          skillName: entry.task.skill_name,
          title: entry.task.title,
          task: entry.task,
        };
      }
      return {
        day,
        isBoss: day % 5 === 0,
        state: 'LOCKED_UNALLOCATED',
        skillName: null,
        title: null,
        task: null,
      };
    });
  }, [planData, todayData]);

  const completedCount = useMemo(
    () => roadmapNodes.filter((n) => n.state === 'COMPLETED').length,
    [roadmapNodes]
  );
  const allocatedCount = useMemo(
    () => roadmapNodes.filter((n) => n.state !== 'LOCKED_UNALLOCATED').length,
    [roadmapNodes]
  );

  const streakSummary = todayData?.streak_summary || historyData?.streak_summary || {
    exp_balance: 0,
    streak_points: 0,
    current_streak: 0,
    longest_streak: 0,
    recoverable_streak: 0,
    auto_streak_protection: true,
  };
  const protectionNotice = bannerMessage || todayData?.protection_notice;
  const activePeers = useMemo(() => peersData?.peers || [], [peersData]);

  const handleSelectNode = useCallback((node) => {
    setSelectedNode(node);
  }, []);

  const handleRefillStreak = useCallback(async () => {
    if (refilling) return;
    setRefilling(true);
    try {
      const res = await refillBrokenStreak();
      setBannerMessage(res.notice);
      historyLoadedRef.current = false;
      await Promise.all([
        loadRoadmapData(undefined, { silent: true }),
        drawerOpen ? loadHistory({ force: true }) : Promise.resolve(),
      ]);
    } catch (err) {
      setBannerMessage(err.message || 'Unable to refill broken streak.');
    } finally {
      if (isMountedRef.current) setRefilling(false);
    }
  }, [refilling, loadRoadmapData, loadHistory, drawerOpen]);

  const handleTaskCompleted = useCallback(async () => {
    historyLoadedRef.current = false;
    await Promise.all([
      loadRoadmapData(undefined, { silent: true }),
      loadPeers(),
      drawerOpen ? loadHistory({ force: true }) : Promise.resolve(),
    ]);
  }, [loadRoadmapData, loadPeers, loadHistory, drawerOpen]);

  const progressPercent = allocatedCount > 0 ? Math.round((completedCount / allocatedCount) * 100) : 0;
  const userInitials = useMemo(() => computeInitials(user?.full_name), [user?.full_name]);

  return (
    <div className="relative flex-1 flex flex-col min-h-0 w-full h-full bg-[#0B0F19] text-white overflow-hidden">
      {/* 1. FLOATING GLASS TOP HUD (Real user EXP, Streak, and Allocation Progress) */}
      <div className="sticky top-0 z-30 px-4 sm:px-6 pt-3 pb-2 pointer-events-none">
        <div className="pointer-events-auto max-w-5xl mx-auto rounded-2xl bg-[#0F172A]/85 backdrop-blur-xl border border-white/15 px-3.5 py-2.5 shadow-[0_14px_40px_rgba(0,0,0,0.55)] flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div
              data-testid="hud-streak"
              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-gradient-to-b from-orange-400 to-rose-600 border border-orange-200/70 border-b-[4px] border-b-rose-950 shadow-[0_0_22px_rgba(249,115,22,0.35)]"
            >
              <Flame className="w-4 h-4 fill-yellow-200 text-yellow-100" />
              <span className="text-xs font-black tracking-tight">
                {streakSummary.current_streak}d Streak
              </span>
            </div>

            <div
              data-testid="hud-exp"
              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-gradient-to-b from-cyan-400 to-blue-600 border border-cyan-200/70 border-b-[4px] border-b-blue-950 shadow-[0_0_22px_rgba(6,182,212,0.3)]"
            >
              <Sparkles className="w-4 h-4 text-cyan-100" />
              <span className="text-xs font-black tracking-tight">
                {Number(streakSummary.exp_balance || 0).toLocaleString()} XP
              </span>
            </div>

            <Link
              to="/rewards"
              data-testid="hud-sp"
              title="Open Rewards dashboard"
              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-[#0F172A] border border-cyan-400/50 shadow-[0_0_16px_rgba(6,182,212,0.25)] text-cyan-200 hover:border-cyan-300 transition-colors"
            >
              <Star className="w-4 h-4 fill-cyan-400/30 text-cyan-300" />
              <span className="text-xs font-black tracking-tight">
                {Number(streakSummary.streak_points || 0).toLocaleString()} SP
              </span>
            </Link>
          </div>

          <div className="flex-1 min-w-[200px] max-w-sm space-y-1">
            <div className="flex items-center justify-between text-[11px] font-extrabold text-slate-200">
              <span>Personalised Learning Roadmap</span>
              <span className="text-cyan-300">
                {completedCount}/{allocatedCount} Cleared
              </span>
            </div>
            <div className="h-2.5 w-full rounded-full bg-slate-900 border border-white/10 overflow-hidden p-0.5">
              <div
                className="h-full rounded-full bg-gradient-to-r from-emerald-400 via-cyan-400 to-violet-400 transition-all duration-500"
                style={{ width: `${progressPercent}%` }}
              />
            </div>
          </div>

          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            data-testid="open-rewards-drawer"
            className="px-3.5 py-1.5 rounded-xl bg-gradient-to-b from-amber-300 to-amber-500 border border-amber-100 border-b-[4px] border-b-amber-900 text-amber-950 text-xs font-black flex items-center gap-1.5 hover:-translate-y-0.5 active:translate-y-0.5 active:border-b-[2px] cursor-pointer"
          >
            <Backpack className="w-4 h-4" />
            <span>Bag</span>
          </button>
        </div>

        {/* Genuine Background Processing Indicator (evaluation / content generation / allocation) */}
        {isSyncPending && (
          <div
            data-testid="evaluation-sync-banner"
            className="pointer-events-auto max-w-5xl mx-auto mt-2 rounded-2xl bg-indigo-950/90 border border-indigo-400/45 px-4 py-2 text-indigo-100 shadow-lg flex items-center gap-2 text-xs font-semibold"
          >
            <RefreshCw className="w-4 h-4 text-cyan-300 animate-spin flex-shrink-0" />
            <span>
              {evaluationInProgress
                ? 'Evaluating your latest interview and identifying knowledge gaps...'
                : contentGenerating
                ? 'Preparing explanation paragraphs and questions for your upcoming day...'
                : 'Allocating your next learning day...'}
            </span>
          </div>
        )}

        {/* Empty Roadmap Guidance Banner (Shown when 0 weaknesses/tasks are allocated yet) */}
        {!loading && allocatedCount === 0 && !isSyncPending && (
          <div
            data-testid="empty-roadmap-banner"
            className="pointer-events-auto max-w-5xl mx-auto mt-2 rounded-2xl bg-slate-900/95 border border-cyan-400/35 px-4 py-2.5 text-slate-100 shadow-lg flex flex-wrap items-center justify-between gap-3"
          >
            <div className="flex items-center gap-2 text-xs font-semibold">
              <Lock className="w-4 h-4 text-cyan-400 flex-shrink-0" />
              <span>
                No quests unlocked yet. Complete a mock interview so IntervAI can turn your detected knowledge gaps into daily quests!
              </span>
            </div>
            <Link
              to="/interview"
              className="px-3.5 py-1.5 rounded-xl bg-gradient-to-b from-emerald-400 to-green-600 border border-emerald-200/70 border-b-[4px] border-b-green-900 text-xs font-black text-white flex items-center gap-1.5 hover:-translate-y-0.5 whitespace-nowrap"
            >
              <BrainCircuit className="w-3.5 h-3.5" />
              Start Mock Interview
            </Link>
          </div>
        )}

        {/* Broken Streak Refill / Protection Banner */}
        {(streakSummary.recoverable_streak > 0 || protectionNotice) && (
          <div className="pointer-events-auto max-w-5xl mx-auto mt-2 rounded-2xl bg-amber-400/95 border border-amber-200 px-4 py-2 text-amber-950 shadow-lg flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-extrabold">
              <ShieldCheck className="w-4 h-4 text-amber-900 flex-shrink-0" />
              <span>
                {streakSummary.recoverable_streak > 0
                  ? `Streak cracked (${streakSummary.recoverable_streak}d)! Keep practicing or refill with 50 XP.`
                  : protectionNotice}
              </span>
            </div>
            {streakSummary.recoverable_streak > 0 && (
              <button
                type="button"
                disabled={refilling || streakSummary.exp_balance < 50}
                onClick={handleRefillStreak}
                data-testid="banner-refill-streak"
                className="px-3 py-1 rounded-xl bg-gradient-to-b from-emerald-400 to-green-600 border border-white border-b-4 border-b-green-900 text-white text-[11px] font-black disabled:opacity-50 cursor-pointer"
              >
                {refilling ? 'Refilling...' : 'Refill (-50 XP)'}
              </button>
            )}
          </div>
        )}
      </div>

      {/* 2 & 3. FULL-WORKSPACE WINDING SAGA WORLD */}
      {loading ? (
        <div className="h-[72vh] flex flex-col items-center justify-center gap-3 text-slate-300">
          <RefreshCw className="w-8 h-8 text-cyan-400 animate-spin" />
          <p className="text-xs font-bold tracking-wide">Loading your Learning Saga Map...</p>
        </div>
      ) : (
        <SagaMap
          nodes={roadmapNodes}
          peers={activePeers}
          userInitials={userInitials}
          onSelectNode={handleSelectNode}
        />
      )}

      {/* 4. CHUNKY GAME MODAL */}
      {selectedNode && selectedNode.task && (
        <ChunkyLevelModal
          task={selectedNode.task}
          onClose={() => setSelectedNode(null)}
          onComplete={handleTaskCompleted}
          streakSummary={streakSummary}
          weaknessesCount={planData?.weaknesses?.length || 0}
        />
      )}

      {/* INVENTORY / STREAK FREEZE DRAWER */}
      <GamificationDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        historyData={historyData}
        loading={historyLoading}
        streakSummary={streakSummary}
        onRefillStreak={handleRefillStreak}
        refilling={refilling}
        onPreferencesUpdated={(updated) =>
          setTodayData((prev) => (prev ? { ...prev, streak_summary: updated } : prev))
        }
      />
    </div>
  );
}
