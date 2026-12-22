import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Award, Flame, RefreshCw, ShieldCheck, Sparkles, Trophy } from 'lucide-react';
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

export default function LearningRoadmap() {
  const [todayData, setTodayData] = useState(null);
  const [planData, setPlanData] = useState(null);
  const [historyData, setHistoryData] = useState(null);
  const [peersData, setPeersData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [selectedNode, setSelectedNode] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [refilling, setRefilling] = useState(false);
  const [bannerMessage, setBannerMessage] = useState(null);

  const loadRoadmapData = useCallback(async (signal) => {
    setLoading(true);
    setError(null);
    try {
      const [today, plan, history, peers] = await Promise.all([
        getTodayLearningTask(signal),
        getLearningPlan(signal),
        getLearningHistory(signal),
        getLearningPeers(signal).catch(() => null),
      ]);
      setTodayData(today);
      setPlanData(plan);
      setHistoryData(history);
      setPeersData(peers);
    } catch (err) {
      if (err?.name === 'CanceledError' || err?.name === 'AbortError' || err?.code === 'ERR_CANCELED') {
        return;
      }
      setError(err.message || 'Unable to load your Learning Saga Map.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadRoadmapData(controller.signal);
    return () => controller.abort();
  }, [loadRoadmapData]);

  const maxNodes = peersData?.max_nodes || 20;

  // Build Day 1..maxNodes spatial map from COMPLETED history + ordered PENDING/ACTIVE queue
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
        task,
      });
    }
    pendingQueue.forEach((task, idx) => {
      allocated.push({
        state: idx === 0 ? 'CURRENT' : 'LOCKED_ALLOCATED',
        skillName: task.skill_name,
        task,
      });
    });

    const nodes = [];
    for (let i = 0; i < maxNodes; i += 1) {
      const item = allocated[i];
      if (item) {
        nodes.push({
          day: i + 1,
          state: item.state,
          skillName: item.skillName,
          task: item.task,
        });
      } else {
        nodes.push({
          day: i + 1,
          state: 'LOCKED_UNALLOCATED',
          skillName: null,
          task: null,
        });
      }
    }
    return nodes;
  }, [planData, maxNodes]);

  const streakSummary = todayData?.streak_summary || historyData?.streak_summary || {
    exp_balance: 0,
    current_streak: 0,
    longest_streak: 0,
    recoverable_streak: 0,
    auto_streak_protection: true,
  };

  const protectionNotice = bannerMessage || todayData?.protection_notice;
  const allocatedCount = roadmapNodes.filter((n) => n.state !== 'LOCKED_UNALLOCATED').length;
  const completedCount = roadmapNodes.filter((n) => n.state === 'COMPLETED').length;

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

  return (
    <div className="min-h-[calc(100vh-4rem)] rounded-3xl bg-gradient-to-b from-[#2e1065] via-[#4c1d95] to-[#1e1b4b] p-3 sm:p-5 text-white shadow-inner">
      <div className="max-w-[520px] mx-auto space-y-3">
        {/* Sticky Glossy Casual Game Top HUD */}
        <div className="rounded-3xl bg-gradient-to-b from-purple-900/95 to-indigo-950/95 border-2 border-amber-300/80 px-3.5 py-2.5 shadow-[0_10px_25px_rgba(15,23,42,0.45)] flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {/* Streak Crystal Pill */}
            <div
              className="flex items-center gap-1.5 px-3 py-1 rounded-full bg-gradient-to-b from-orange-400 to-rose-600 border-2 border-white border-b-4 border-b-rose-900 shadow-sm"
              data-testid="hud-streak"
            >
              <Flame className="w-4 h-4 fill-yellow-200 text-yellow-100" />
              <span className="text-xs font-black">{streakSummary.current_streak}d Streak</span>
            </div>

            {/* EXP Gem Pill */}
            <div
              className="flex items-center gap-1.5 px-3 py-1 rounded-full bg-gradient-to-b from-sky-400 to-blue-600 border-2 border-white border-b-4 border-b-blue-900 shadow-sm"
              data-testid="hud-exp"
            >
              <Sparkles className="w-4 h-4 text-yellow-200" />
              <span className="text-xs font-black">{streakSummary.exp_balance} EXP</span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="px-2.5 py-1 rounded-full bg-white/15 border border-white/25 text-[11px] font-extrabold text-amber-200">
              {completedCount}/{allocatedCount} Done · {maxNodes} Map
            </span>
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              data-testid="open-rewards-drawer"
              className="px-3 py-1 rounded-full bg-gradient-to-b from-amber-300 to-amber-500 border-2 border-white border-b-4 border-b-amber-800 text-amber-950 text-xs font-black flex items-center gap-1 cursor-pointer hover:brightness-105 active:translate-y-0.5"
            >
              <Trophy className="w-3.5 h-3.5" />
              Bag
            </button>
          </div>
        </div>

        {/* Broken-Streak Refill or Protection Notice */}
        {(streakSummary.recoverable_streak > 0 || protectionNotice) && (
          <div className="rounded-2xl bg-gradient-to-r from-amber-300 via-yellow-200 to-amber-300 border-2 border-amber-700 px-3.5 py-2.5 text-amber-950 shadow-md flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-extrabold">
              <ShieldCheck className="w-4 h-4 text-amber-800 flex-shrink-0" />
              <span>
                {streakSummary.recoverable_streak > 0
                  ? `Streak cracked (${streakSummary.recoverable_streak}d)! Finish today's task or refill with 50 EXP.`
                  : protectionNotice}
              </span>
            </div>
            {streakSummary.recoverable_streak > 0 && (
              <button
                type="button"
                disabled={refilling || streakSummary.exp_balance < 50}
                onClick={handleRefillStreak}
                data-testid="banner-refill-streak"
                className="px-3 py-1 rounded-xl bg-gradient-to-b from-emerald-400 to-green-600 border-2 border-white border-b-4 border-b-green-900 text-white text-[11px] font-black disabled:opacity-50 cursor-pointer"
              >
                {refilling ? 'Refilling...' : 'Refill (-50 EXP)'}
              </button>
            )}
          </div>
        )}

        {/* Loading / Error / Fantasy World Stage */}
        {loading ? (
          <div className="h-[68vh] rounded-[2rem] bg-purple-900/50 border-4 border-pink-300/40 flex flex-col items-center justify-center gap-3">
            <RefreshCw className="w-9 h-9 text-amber-300 animate-spin" />
            <p className="text-sm font-black tracking-wide text-pink-100">
              Loading Candy Learning World...
            </p>
          </div>
        ) : error ? (
          <div className="rounded-[2rem] bg-rose-950/90 border-4 border-rose-400 p-6 text-center space-y-3">
            <p className="text-sm font-bold text-rose-100">{error}</p>
            <button
              type="button"
              onClick={() => loadRoadmapData()}
              className="px-5 py-2.5 rounded-2xl bg-gradient-to-b from-amber-400 to-orange-500 border-2 border-white border-b-4 border-b-orange-800 text-xs font-black text-white cursor-pointer"
            >
              Retry Loading World
            </button>
          </div>
        ) : (
          <SagaMap
            nodes={roadmapNodes}
            peers={peersData?.peers || []}
            maxNodes={maxNodes}
            onSelectNode={(node) => setSelectedNode(node)}
          />
        )}

        {allocatedCount === 0 && !loading && !error && (
          <div className="rounded-2xl bg-white/15 border border-white/25 px-4 py-3 text-center text-xs font-bold text-pink-100 flex items-center justify-center gap-2">
            <Award className="w-4 h-4 text-amber-300 flex-shrink-0" />
            All {maxNodes} days stay locked until you complete a mock interview and unlock your personalized weaknesses!
          </div>
        )}
      </div>

      {/* Chunky Level Pop Modal */}
      {selectedNode && (
        <ChunkyLevelModal
          node={selectedNode}
          leaderboard={peersData?.leaderboard_by_day?.[selectedNode.day] || []}
          onClose={() => setSelectedNode(null)}
          onCompleted={handleTaskCompleted}
        />
      )}

      {/* Trophy & EXP Ledger Drawer */}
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
