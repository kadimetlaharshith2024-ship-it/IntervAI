import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Backpack, BrainCircuit, Flame, Lock, RefreshCw, ShieldCheck, Sparkles } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
  getLearningHistory,
  getLearningPeers,
  getLearningPlan,
  getTodayLearningTask,
  refillBrokenStreak,
} from '../api/learning';
import SagaMap from '../components/learning/SagaMap';
import ChunkyLevelModal from '../components/learning/ChunkyLevelModal';
import GamificationDrawer from '../components/learning/GamificationDrawer';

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
  const [peersData, setPeersData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedNode, setSelectedNode] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [refilling, setRefilling] = useState(false);
  const [bannerMessage, setBannerMessage] = useState(null);

  const loadRoadmapData = useCallback(async (signal) => {
    setLoading(true);
    try {
      const [today, plan, history, peers] = await Promise.all([
        getTodayLearningTask(signal).catch(() => null),
        getLearningPlan(signal).catch(() => null),
        getLearningHistory(signal).catch(() => null),
        getLearningPeers(signal).catch(() => null),
      ]);
      if (today) setTodayData(today);
      if (plan) setPlanData(plan);
      if (history) setHistoryData(history);
      if (peers) setPeersData(peers);
    } catch {
      // Render locked roadmap safely if offline without fake completed nodes
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadRoadmapData(controller.signal);
    return () => controller.abort();
  }, [loadRoadmapData]);

  const totalNodes = peersData?.max_nodes || 20;

  // Build Day 1..totalNodes strictly from real DB tasks; unallocated days stay LOCKED
  const roadmapNodes = useMemo(() => {
    const completedAsc = [...(planData?.completed_recent || [])].reverse();
    const pendingQueue = [...(planData?.pending_tasks || [])].sort(
      (a, b) => a.queue_position - b.queue_position
    );

    const allocated = [];
    for (const task of completedAsc) {
      allocated.push({
        state: 'COMPLETED',
        skillName: task.skill_name,
        title: task.title,
        task,
      });
    }
    pendingQueue.forEach((task, idx) => {
      allocated.push({
        state: idx === 0 ? 'CURRENT' : 'LOCKED_ALLOCATED',
        skillName: task.skill_name,
        title: task.title,
        task,
      });
    });

    return Array.from({ length: totalNodes }, (_, i) => {
      const item = allocated[i];
      if (item) {
        return {
          day: i + 1,
          isBoss: (i + 1) % 5 === 0,
          state: item.state,
          skillName: item.skillName,
          title: item.title,
          task: item.task,
        };
      }
      return {
        day: i + 1,
        isBoss: (i + 1) % 5 === 0,
        state: 'LOCKED_UNALLOCATED',
        skillName: null,
        title: `Day ${i + 1} · Locked`,
        task: null,
      };
    });
  }, [planData, totalNodes]);

  const completedCount = roadmapNodes.filter((n) => n.state === 'COMPLETED').length;
  const allocatedCount = roadmapNodes.filter((n) => n.state !== 'LOCKED_UNALLOCATED').length;
  const streakSummary = todayData?.streak_summary || historyData?.streak_summary || {
    exp_balance: 0,
    current_streak: 0,
    longest_streak: 0,
    recoverable_streak: 0,
    auto_streak_protection: true,
  };
  const protectionNotice = bannerMessage || todayData?.protection_notice;
  const activePeers = peersData?.peers || [];

  const handleRefillStreak = async () => {
    if (refilling) return;
    setRefilling(true);
    try {
      const res = await refillBrokenStreak();
      setBannerMessage(res.notice);
      await loadRoadmapData();
    } catch (err) {
      setBannerMessage(err.message || 'Unable to refill broken streak.');
    } finally {
      setRefilling(false);
    }
  };

  const handleTaskCompleted = async () => {
    await loadRoadmapData();
  };

  const progressPercent = allocatedCount > 0 ? Math.round((completedCount / allocatedCount) * 100) : 0;
  const userInitials = computeInitials(user?.full_name);

  return (
    <div className="relative flex-1 w-full h-full bg-[#0B0F19] text-white overflow-hidden">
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

        {/* Empty Roadmap Guidance Banner (Shown when 0 weaknesses/tasks are allocated yet) */}
        {!loading && allocatedCount === 0 && (
          <div
            data-testid="empty-roadmap-banner"
            className="pointer-events-auto max-w-5xl mx-auto mt-2 rounded-2xl bg-slate-900/95 border border-cyan-400/35 px-4 py-2.5 text-slate-100 shadow-lg flex flex-wrap items-center justify-between gap-3"
          >
            <div className="flex items-center gap-2 text-xs font-semibold">
              <Lock className="w-4 h-4 text-cyan-400 flex-shrink-0" />
              <span>
                All {totalNodes} days are locked. Complete a mock interview so IntervAI can turn your detected knowledge gaps into daily quests!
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
          onSelectNode={(node) => setSelectedNode(node)}
        />
      )}

      {/* 4. CHUNKY GAME MODAL */}
      {selectedNode && (
        <ChunkyLevelModal
          node={selectedNode}
          leaderboard={peersData?.leaderboard_by_day?.[selectedNode.day] || []}
          onClose={() => setSelectedNode(null)}
          onCompleted={handleTaskCompleted}
        />
      )}

      {/* INVENTORY / STREAK FREEZE DRAWER */}
      <GamificationDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        historyData={historyData}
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
