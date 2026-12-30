import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  ArrowRightLeft,
  Award,
  CheckCircle2,
  Flame,
  Lock,
  Play,
  RefreshCw,
  Shirt,
  Sparkles,
  Star,
  X,
} from 'lucide-react';
import {
  convertExpToStreakPoints,
  getLearningHistory,
  getRewardsCatalog,
  isAbortError,
  redeemReward,
} from '../api/learning';
import LearningContributionHeatmap from '../components/learning/LearningContributionHeatmap';

const DEFAULT_FOOTER_NOTE = 'Every Academic year the Rewards changes so WORK HARD TO CLAIM THEM';

function resolveBackendOrigin() {
  const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';
  return apiUrl.replace(/\/api\/v1\/?$/, '');
}

function buildMediaUrl(relativePath) {
  if (!relativePath) return null;
  if (relativePath.startsWith('http://') || relativePath.startsWith('https://')) {
    return relativePath;
  }
  return `${resolveBackendOrigin()}${relativePath}`;
}

export default function Rewards() {
  const [rewardsData, setRewardsData] = useState(null);
  const [historyData, setHistoryData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

  const [selectedCode, setSelectedCode] = useState(null);
  const [merchView, setMerchView] = useState('video');
  const [convertExpInput, setConvertExpInput] = useState('10');
  const [converting, setConverting] = useState(false);
  const [redeemingCode, setRedeemingCode] = useState(null);
  const [feedback, setFeedback] = useState(null);

  const isMountedRef = useRef(true);
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const loadData = useCallback(async (signal) => {
    setLoadError(null);
    try {
      const [catalogRes, historyRes] = await Promise.all([
        getRewardsCatalog(signal),
        getLearningHistory(signal),
      ]);
      if (!isMountedRef.current || signal?.aborted) return;
      setRewardsData(catalogRes);
      setHistoryData(historyRes);
    } catch (err) {
      if (!isAbortError(err) && isMountedRef.current) {
        setLoadError(err.message || 'Unable to load rewards data.');
      }
    } finally {
      if (isMountedRef.current && !signal?.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  const rewards = rewardsData?.rewards || [];
  const rate = rewardsData?.exp_to_sp_rate || 10;
  const spPerDay = rewardsData?.streak_points_per_day || 50;
  const footerNote = rewardsData?.academic_year_note || DEFAULT_FOOTER_NOTE;

  const summary = rewardsData?.streak_summary || historyData?.streak_summary || {
    exp_balance: 0,
    streak_points: 0,
    current_streak: 0,
    longest_streak: 0,
  };
  const expBalance = Number(summary.exp_balance || 0);
  const streakPoints = Number(summary.streak_points || 0);
  const currentStreak = Number(summary.current_streak || 0);
  const dailyActivity = historyData?.daily_activity || [];
  const convertibleMax = Math.floor(expBalance / rate) * rate;

  const selectedReward = useMemo(
    () => rewards.find((r) => r.code === selectedCode) || null,
    [rewards, selectedCode]
  );

  // Fill pipeline track proportionally across milestone stops
  const pipelineFillPercent = useMemo(() => {
    if (rewards.length <= 1) return 0;
    if (streakPoints >= rewards[rewards.length - 1].cost_sp) return 100;
    if (streakPoints <= 0) return 0;

    let prevCost = 0;
    for (let i = 0; i < rewards.length; i += 1) {
      const targetCost = rewards[i].cost_sp;
      if (streakPoints <= targetCost) {
        const segmentStart = i === 0 ? 0 : ((i - 1) / (rewards.length - 1)) * 100;
        const segmentEnd = (i / (rewards.length - 1)) * 100;
        const ratio = (streakPoints - prevCost) / Math.max(1, targetCost - prevCost);
        return Math.min(100, Math.max(0, segmentStart + ratio * (segmentEnd - segmentStart)));
      }
      prevCost = targetCost;
    }
    return 0;
  }, [rewards, streakPoints]);

  const showFeedback = (type, message) => {
    setFeedback({ type, message });
    window.setTimeout(() => {
      setFeedback((curr) => (curr?.message === message ? null : curr));
    }, 4000);
  };

  const handleOpenReward = (reward) => {
    setSelectedCode(reward.code);
    if (reward.type === 'merch') {
      setMerchView(reward.has_video ? 'video' : 'front');
    }
  };

  const handleConvert = async (amountOverride) => {
    const rawAmount = amountOverride ?? Number(convertExpInput);
    if (!Number.isFinite(rawAmount) || rawAmount < rate || rawAmount % rate !== 0) {
      showFeedback('error', `Enter a positive multiple of ${rate} XP (e.g. ${rate}, ${rate * 5}, ${rate * 10}).`);
      return;
    }
    if (rawAmount > expBalance) {
      showFeedback('error', `Insufficient EXP. Available balance is ${expBalance.toLocaleString()} XP.`);
      return;
    }

    setConverting(true);
    try {
      const idemKey = `rewards-ui-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = await convertExpToStreakPoints(rawAmount, idemKey);
      showFeedback('success', res.notice);
      await loadData();
    } catch (err) {
      showFeedback('error', err.message || 'Conversion failed.');
    } finally {
      if (isMountedRef.current) setConverting(false);
    }
  };

  const handleRedeem = async (reward) => {
    if (!reward || reward.redeemed || redeemingCode) return;
    setRedeemingCode(reward.code);
    try {
      const res = await redeemReward(reward.code);
      showFeedback('success', res.notice);
      window.dispatchEvent(new CustomEvent('intervai:rewards-updated'));
      await loadData();
    } catch (err) {
      showFeedback('error', err.message || 'Unable to redeem reward.');
    } finally {
      if (isMountedRef.current) setRedeemingCode(null);
    }
  };

  return (
    <div className="min-h-[calc(100vh-3.5rem)] w-full bg-[#090E1A] text-slate-100 px-4 sm:px-6 lg:px-8 py-6">
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Header + Key Metrics + EXP -> SP Converter */}
        <header className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-white">Rewards</h1>
            <p className="text-sm text-slate-400 mt-0.5">
              Track daily streak contributions, convert EXP into Streak Points, and claim milestones.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-[#0F172A]/85 border border-slate-700/60 backdrop-blur-md">
              <Flame className="w-4 h-4 text-cyan-400" />
              <div>
                <p className="text-[10px] font-medium uppercase tracking-wider text-slate-400">Streak</p>
                <p className="text-sm font-bold text-white leading-none">{currentStreak} days</p>
              </div>
            </div>

            <div className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-[#0F172A]/85 border border-slate-700/60 backdrop-blur-md">
              <Sparkles className="w-4 h-4 text-blue-400" />
              <div>
                <p className="text-[10px] font-medium uppercase tracking-wider text-slate-400">EXP</p>
                <p className="text-sm font-bold text-white leading-none">{expBalance.toLocaleString()}</p>
              </div>
            </div>

            <div className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-[#0F172A]/85 border border-cyan-500/40 shadow-[0_0_20px_rgba(6,182,212,0.12)] backdrop-blur-md">
              <Star className="w-4 h-4 text-cyan-300 fill-cyan-400/20" />
              <div>
                <p className="text-[10px] font-medium uppercase tracking-wider text-cyan-300/90">Streak Points</p>
                <p data-testid="rewards-sp-balance" className="text-sm font-bold text-white leading-none">
                  {streakPoints.toLocaleString()} SP
                </p>
              </div>
            </div>
          </div>
        </header>

        {/* Feedback Banner */}
        <AnimatePresence>
          {feedback && (
            <motion.div
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.2 }}
              className={`rounded-xl px-4 py-2.5 text-xs font-semibold border ${
                feedback.type === 'success'
                  ? 'bg-cyan-500/10 border-cyan-400/40 text-cyan-200'
                  : 'bg-rose-500/10 border-rose-400/40 text-rose-200'
              }`}
            >
              {feedback.message}
            </motion.div>
          )}
        </AnimatePresence>

        {loadError && (
          <div className="rounded-xl px-4 py-3 bg-rose-500/10 border border-rose-400/40 text-xs font-medium text-rose-200 flex items-center justify-between gap-3">
            <span>{loadError}</span>
            <button
              type="button"
              onClick={() => loadData()}
              className="px-3 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 text-rose-100 font-semibold cursor-pointer"
            >
              Retry
            </button>
          </div>
        )}

        {loading ? (
          <div className="py-20 flex flex-col items-center justify-center gap-3 text-slate-400">
            <RefreshCw className="w-6 h-6 text-cyan-400 animate-spin" />
            <p className="text-xs font-medium">Loading contribution heatmap & rewards...</p>
          </div>
        ) : (
          <>
            {/* 1. TOP: 52-Week Learning Contribution Heatmap */}
            <LearningContributionHeatmap dailyActivity={dailyActivity} />

            {/* 2. EXP -> SP Conversion Bar */}
            <section className="rounded-2xl bg-[#0F172A]/80 backdrop-blur-xl border border-slate-700/60 p-4 flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold text-white">Convert EXP to Streak Points</h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Earn <span className="text-cyan-300 font-semibold">+{spPerDay} SP</span> on every streak day, or convert at{' '}
                  <span className="text-blue-300 font-semibold">{rate} EXP = 1 SP</span>.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-slate-950/80 border border-slate-700/70">
                  <Sparkles className="w-3.5 h-3.5 text-blue-400" />
                  <input
                    type="number"
                    min={rate}
                    step={rate}
                    value={convertExpInput}
                    onChange={(e) => setConvertExpInput(e.target.value)}
                    aria-label="EXP amount to convert"
                    className="w-20 bg-transparent text-xs font-semibold text-white focus:outline-none text-right"
                  />
                  <span className="text-[11px] font-medium text-slate-400">EXP</span>
                </div>

                <span className="text-xs text-slate-400 font-medium">
                  → +{Math.floor(Math.max(0, Number(convertExpInput) || 0) / rate)} SP
                </span>

                <button
                  type="button"
                  disabled={converting || convertibleMax < rate}
                  onClick={() => handleConvert()}
                  data-testid="convert-exp-btn"
                  className="px-4 py-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-cyan-500 hover:from-blue-500 hover:to-cyan-400 text-xs font-semibold text-white shadow-[0_0_16px_rgba(6,182,212,0.25)] transition-all disabled:opacity-45 disabled:cursor-not-allowed flex items-center gap-1.5 cursor-pointer"
                >
                  <ArrowRightLeft className="w-3.5 h-3.5" />
                  <span>{converting ? 'Converting...' : 'Convert'}</span>
                </button>

                {convertibleMax >= rate && (
                  <button
                    type="button"
                    disabled={converting}
                    onClick={() => {
                      setConvertExpInput(String(convertibleMax));
                      handleConvert(convertibleMax);
                    }}
                    className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-600/60 text-xs font-semibold text-cyan-300 transition-colors cursor-pointer"
                  >
                    MAX ({convertibleMax.toLocaleString()})
                  </button>
                )}
              </div>
            </section>

            {/* 3. BOTTOM: True Horizontal Milestone Pipeline (-----O-----O-----O-----) */}
            <section
              data-testid="rewards-pipeline"
              className="rounded-2xl bg-[#0F172A]/80 backdrop-blur-xl border border-slate-700/60 shadow-[0_12px_36px_rgba(2,6,23,0.5)] p-5 sm:p-6"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 mb-6">
                <div>
                  <h2 className="text-sm font-semibold text-white">Rewards Pipeline</h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Select any milestone circle to inspect the reward preview and claim it.
                  </p>
                </div>
                <span className="text-xs font-medium text-cyan-300">
                  {streakPoints.toLocaleString()} SP available
                </span>
              </div>

              <div className="overflow-x-auto pb-3 pt-2">
                <div className="relative min-w-[780px] px-4">
                  {/* Horizontal Connecting Track */}
                  <div className="relative flex items-start justify-between">
                    {/* Base muted rail */}
                    <div
                      aria-hidden="true"
                      className="absolute left-7 right-7 top-7 h-[3px] rounded-full bg-slate-700/80"
                    />
                    {/* Active electric-blue -> cyan fill rail */}
                    <motion.div
                      aria-hidden="true"
                      className="absolute left-7 top-7 h-[3px] rounded-full bg-gradient-to-r from-blue-500 via-cyan-400 to-violet-400 shadow-[0_0_12px_rgba(34,211,238,0.45)]"
                      initial={{ width: 0 }}
                      animate={{ width: `calc((100% - 3.5rem) * ${pipelineFillPercent / 100})` }}
                      transition={{ duration: 0.6, ease: 'easeOut' }}
                    />

                    {/* Circular Nodes (O) */}
                    {rewards.map((reward) => {
                      const isMerch = reward.type === 'merch';
                      const isSelected = selectedCode === reward.code;
                      const isAffordable = !reward.redeemed && streakPoints >= reward.cost_sp;
                      const frontUrl = buildMediaUrl(reward.image_front_url);
                      const badgeNodeUrl = buildMediaUrl(
                        reward.redeemed
                          ? reward.badge_image_url || reward.badge_locked_image_url
                          : reward.badge_locked_image_url || reward.badge_image_url
                      );

                      return (
                        <button
                          key={reward.code}
                          type="button"
                          onClick={() => handleOpenReward(reward)}
                          data-testid={`reward-node-${reward.code}`}
                          title={`${reward.name} — ${reward.cost_sp.toLocaleString()} SP`}
                          className="relative z-10 flex flex-col items-center group cursor-pointer focus:outline-none"
                        >
                          {/* The Circle (O) containing just logo or symbol */}
                          <span
                            className={`relative w-14 h-14 rounded-full flex items-center justify-center transition-all duration-200 border-2 overflow-hidden ${
                              isSelected
                                ? 'bg-slate-900 border-cyan-300 shadow-[0_0_24px_rgba(34,211,238,0.5)] scale-110'
                                : reward.redeemed
                                ? 'bg-emerald-950/90 border-emerald-400 shadow-[0_0_16px_rgba(16,185,129,0.35)]'
                                : isAffordable
                                ? 'bg-slate-900 border-cyan-400 shadow-[0_0_18px_rgba(6,182,212,0.35)] group-hover:scale-105'
                                : 'bg-[#0B1220] border-slate-600/80 group-hover:border-slate-400 group-hover:scale-105'
                            }`}
                          >
                            {isMerch && frontUrl ? (
                              <img
                                src={frontUrl}
                                alt={reward.name}
                                className="w-10 h-10 object-contain"
                              />
                            ) : isMerch ? (
                              <Shirt className="w-6 h-6 text-cyan-300" />
                            ) : badgeNodeUrl ? (
                              <img
                                src={badgeNodeUrl}
                                alt={reward.name}
                                className="w-11 h-11 object-contain"
                              />
                            ) : (
                              <Award
                                className={`w-6 h-6 ${
                                  reward.redeemed
                                    ? 'text-emerald-300'
                                    : isAffordable
                                    ? 'text-cyan-300'
                                    : 'text-slate-400 group-hover:text-slate-200'
                                }`}
                              />
                            )}

                            {reward.redeemed && (
                              <span className="absolute -bottom-0.5 -right-0.5 w-5 h-5 rounded-full bg-emerald-500 border-2 border-[#0F172A] flex items-center justify-center">
                                <CheckCircle2 className="w-3 h-3 text-white" />
                              </span>
                            )}
                            {isMerch && reward.has_video && (
                              <span className="absolute top-0.5 right-1 w-3.5 h-3.5 rounded-full bg-cyan-500 border border-[#0F172A] flex items-center justify-center">
                                <Play className="w-2 h-2 text-slate-950 fill-slate-950" />
                              </span>
                            )}
                          </span>

                          {/* SP Target Label directly under circle */}
                          <span
                            className={`mt-2.5 text-[11px] font-bold tracking-tight ${
                              reward.redeemed
                                ? 'text-emerald-300'
                                : isAffordable
                                ? 'text-cyan-300'
                                : 'text-slate-300'
                            }`}
                          >
                            {reward.cost_sp.toLocaleString()} SP
                          </span>
                          <span className="text-[10px] text-slate-500 font-medium">
                            {isMerch ? reward.name.replace('IntervAI ', '') : `~${reward.min_days_hint}d`}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Required Academic Year Footer Note */}
              <p
                data-testid="rewards-footer-note"
                className="mt-5 pt-4 border-t border-slate-800/80 text-center text-xs font-semibold tracking-wide text-slate-300"
              >
                {footerNote}
              </p>
            </section>
          </>
        )}
      </div>

      {/* Smooth Popout Preview Modal when a Pipeline Circle is Clicked */}
      <AnimatePresence>
        {selectedReward && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={() => setSelectedCode(null)}
            className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/75 backdrop-blur-md"
            role="dialog"
            aria-modal="true"
            aria-label={selectedReward.name}
          >
            <motion.div
              initial={{ opacity: 0, scale: 0.94, y: 12 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.94, y: 12 }}
              transition={{ duration: 0.26, ease: [0.22, 1, 0.36, 1] }}
              onClick={(e) => e.stopPropagation()}
              data-testid="reward-popout-modal"
              className="w-full max-w-md rounded-2xl bg-[#0F172A]/95 border border-slate-600/70 shadow-[0_24px_70px_rgba(2,6,23,0.8)] p-6 text-slate-100 space-y-5"
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="inline-block px-2 py-0.5 rounded-md bg-cyan-500/15 border border-cyan-400/30 text-[10px] font-semibold uppercase tracking-wider text-cyan-300 mb-1.5">
                    {selectedReward.type === 'merch' ? 'Exclusive Merch' : 'Achievement Badge'}
                  </span>
                  <h3 className="text-lg font-bold text-white leading-tight">
                    {selectedReward.name}
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedCode(null)}
                  aria-label="Close reward preview"
                  className="w-8 h-8 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 flex items-center justify-center cursor-pointer transition-colors"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {/* Large Smooth Preview Area */}
              {selectedReward.type === 'merch' ? (
                <div className="space-y-2.5">
                  <div className="w-full h-64 rounded-xl bg-slate-950/90 border border-slate-700/70 overflow-hidden flex items-center justify-center">
                    {merchView === 'video' && selectedReward.has_video ? (
                      <video
                        key={selectedReward.video_360_url}
                        src={buildMediaUrl(selectedReward.video_360_url)}
                        autoPlay
                        loop
                        muted
                        playsInline
                        controls
                        data-testid="merch-360-video"
                        className="w-full h-full object-contain"
                      />
                    ) : (
                      <img
                        src={buildMediaUrl(
                          merchView === 'back'
                            ? selectedReward.image_back_url || selectedReward.image_front_url
                            : selectedReward.image_front_url
                        )}
                        alt={`${selectedReward.name} ${merchView}`}
                        className="w-full h-full object-contain p-3"
                      />
                    )}
                  </div>

                  <div className="flex items-center justify-center gap-2">
                    {selectedReward.has_video && (
                      <button
                        type="button"
                        onClick={() => setMerchView('video')}
                        className={`px-3 py-1 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                          merchView === 'video'
                            ? 'bg-cyan-500/20 text-cyan-200 border border-cyan-400/50'
                            : 'bg-slate-800 text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        360° Video
                      </button>
                    )}
                    {selectedReward.image_front_url && (
                      <button
                        type="button"
                        onClick={() => setMerchView('front')}
                        className={`px-3 py-1 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                          merchView === 'front'
                            ? 'bg-cyan-500/20 text-cyan-200 border border-cyan-400/50'
                            : 'bg-slate-800 text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        Front
                      </button>
                    )}
                    {selectedReward.image_back_url && (
                      <button
                        type="button"
                        onClick={() => setMerchView('back')}
                        className={`px-3 py-1 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                          merchView === 'back'
                            ? 'bg-cyan-500/20 text-cyan-200 border border-cyan-400/50'
                            : 'bg-slate-800 text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        Back
                      </button>
                    )}
                  </div>

                  {!selectedReward.has_video && (
                    <p className="text-center text-[11px] text-slate-400">
                      360° video will appear here automatically once added to /rewards.
                    </p>
                  )}
                </div>
              ) : (
                <div className="py-6 rounded-xl bg-slate-950/75 border border-slate-700/60 flex flex-col items-center justify-center gap-3">
                  {selectedReward.badge_image_url ? (
                    <img
                      src={buildMediaUrl(selectedReward.badge_image_url)}
                      alt={selectedReward.name}
                      data-testid="badge-unlocked-preview"
                      className="w-36 h-36 object-contain drop-shadow-[0_0_24px_rgba(34,211,238,0.28)]"
                    />
                  ) : (
                    <div className="w-24 h-24 rounded-full bg-gradient-to-b from-blue-500/20 to-violet-500/20 border-2 border-cyan-400/60 shadow-[0_0_40px_rgba(34,211,238,0.28)] flex items-center justify-center">
                      <Award className="w-12 h-12 text-cyan-300" />
                    </div>
                  )}
                  <p className="text-xs font-medium text-slate-400">
                    Maintain ~{selectedReward.min_days_hint} days of practice
                  </p>
                </div>
              )}

              <p className="text-sm text-slate-300">{selectedReward.description}</p>

              <div className="flex items-center justify-between pt-3 border-t border-slate-800">
                <div>
                  <p className="text-[11px] text-slate-400">Required Streak Points</p>
                  <p className="text-base font-bold text-cyan-300">
                    {selectedReward.cost_sp.toLocaleString()} SP
                  </p>
                </div>

                {selectedReward.redeemed ? (
                  <span className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-500/15 border border-emerald-400/40 text-xs font-semibold text-emerald-300">
                    <CheckCircle2 className="w-4 h-4" />
                    Claimed
                  </span>
                ) : streakPoints >= selectedReward.cost_sp ? (
                  <button
                    type="button"
                    disabled={redeemingCode === selectedReward.code}
                    onClick={() => handleRedeem(selectedReward)}
                    data-testid="redeem-reward-btn"
                    className="px-5 py-2 rounded-xl bg-gradient-to-r from-blue-600 to-cyan-500 hover:from-blue-500 hover:to-cyan-400 text-xs font-semibold text-white shadow-[0_0_20px_rgba(6,182,212,0.3)] disabled:opacity-50 cursor-pointer transition-all"
                  >
                    {redeemingCode === selectedReward.code ? 'Claiming...' : 'Claim Reward'}
                  </button>
                ) : (
                  <span className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-800/90 border border-slate-700 text-xs font-medium text-slate-300">
                    <Lock className="w-3.5 h-3.5 text-slate-400" />
                    Need {(selectedReward.cost_sp - streakPoints).toLocaleString()} more SP
                  </span>
                )}
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
