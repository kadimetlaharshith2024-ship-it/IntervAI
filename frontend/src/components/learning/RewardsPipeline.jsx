import React, { useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  ArrowRightLeft,
  Award,
  CheckCircle2,
  Flame,
  Gift,
  Lock,
  Play,
  Shirt,
  Sparkles,
  X,
} from 'lucide-react';
import { convertExpToStreakPoints, redeemReward } from '../../api/learning';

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

export default function RewardsPipeline({
  rewardsData,
  streakSummary,
  onRewardsUpdated,
}) {
  const [selectedCode, setSelectedCode] = useState(null);
  const [merchView, setMerchView] = useState('video');
  const [convertExpInput, setConvertExpInput] = useState(10);
  const [converting, setConverting] = useState(false);
  const [redeemingCode, setRedeemingCode] = useState(null);
  const [feedback, setFeedback] = useState(null);

  const rewards = rewardsData?.rewards || [];
  const rate = rewardsData?.exp_to_sp_rate || 10;
  const spPerDay = rewardsData?.streak_points_per_day || 50;
  const footerNote = rewardsData?.academic_year_note || DEFAULT_FOOTER_NOTE;

  const liveStreakPoints =
    streakSummary?.streak_points ?? rewardsData?.streak_summary?.streak_points ?? 0;
  const liveExpBalance =
    streakSummary?.exp_balance ?? rewardsData?.streak_summary?.exp_balance ?? 0;

  const selectedReward = useMemo(
    () => rewards.find((r) => r.code === selectedCode) || null,
    [rewards, selectedCode]
  );

  const maxCost = useMemo(() => {
    if (rewards.length === 0) return 9350;
    return Math.max(...rewards.map((r) => r.cost_sp));
  }, [rewards]);

  const progressPct = Math.min(100, Math.round((liveStreakPoints / maxCost) * 100));
  const convertibleMax = Math.floor(liveExpBalance / rate) * rate;

  const showFeedback = (type, message) => {
    setFeedback({ type, message });
    window.setTimeout(() => {
      setFeedback((curr) => (curr?.message === message ? null : curr));
    }, 3600);
  };

  const handleToggleReward = (reward) => {
    if (selectedCode === reward.code) {
      setSelectedCode(null);
      return;
    }
    setSelectedCode(reward.code);
    if (reward.type === 'merch') {
      setMerchView(reward.has_video ? 'video' : 'front');
    }
  };

  const handleConvert = async (amountOverride) => {
    const rawAmount = amountOverride ?? Number(convertExpInput);
    if (!Number.isFinite(rawAmount) || rawAmount < rate || rawAmount % rate !== 0) {
      showFeedback('error', `Enter a multiple of ${rate} XP (e.g. ${rate}, ${rate * 5}, ${rate * 10}).`);
      return;
    }
    if (rawAmount > liveExpBalance) {
      showFeedback('error', `Not enough XP. You have ${liveExpBalance} XP available.`);
      return;
    }
    setConverting(true);
    try {
      const idemKey = `ui-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = await convertExpToStreakPoints(rawAmount, idemKey);
      showFeedback('success', res.notice);
      if (onRewardsUpdated) await onRewardsUpdated(res.streak_summary);
    } catch (err) {
      showFeedback('error', err.message || 'Conversion failed.');
    } finally {
      setConverting(false);
    }
  };

  const handleRedeem = async (reward) => {
    if (redeemingCode || reward.redeemed) return;
    setRedeemingCode(reward.code);
    try {
      const res = await redeemReward(reward.code);
      showFeedback('success', res.notice);
      window.dispatchEvent(new CustomEvent('intervai:rewards-updated'));
      if (onRewardsUpdated) await onRewardsUpdated(res.streak_summary);
    } catch (err) {
      showFeedback('error', err.message || 'Could not redeem reward.');
    } finally {
      setRedeemingCode(null);
    }
  };

  return (
    <section
      id="rewards-pipeline"
      data-testid="rewards-pipeline"
      className="relative z-20 w-full max-w-5xl mx-auto px-4 sm:px-6 pt-4 pb-5"
    >
      <div className="rounded-2xl bg-[#0F172A]/95 backdrop-blur-xl border border-white/15 shadow-[0_14px_40px_rgba(0,0,0,0.55)] p-4 space-y-3.5">
        {/* Top Row: Title, Balances, and Compact EXP -> SP Converter */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-b from-amber-300 to-orange-600 border border-white/50 flex items-center justify-center text-white shadow">
              <Gift className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-sm font-black text-white leading-tight">Rewards Pipeline</h2>
              <p className="text-[11px] font-semibold text-slate-400">
                +{spPerDay} SP per streak day • {rate} XP = 1 SP
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div
              data-testid="pipeline-sp-balance"
              className="flex items-center gap-1.5 px-3 py-1 rounded-xl bg-amber-500/15 border border-amber-400/40 text-amber-200 text-xs font-black"
            >
              <Flame className="w-3.5 h-3.5 text-amber-400 fill-amber-400/40" />
              <span>{Number(liveStreakPoints).toLocaleString()} SP</span>
            </div>

            <div className="flex items-center gap-1.5 bg-slate-900/90 border border-white/10 rounded-xl px-2 py-1">
              <Sparkles className="w-3.5 h-3.5 text-cyan-400" />
              <input
                type="number"
                min={rate}
                step={rate}
                value={convertExpInput}
                onChange={(e) => setConvertExpInput(e.target.value)}
                aria-label="EXP to convert"
                className="w-16 bg-transparent text-xs font-bold text-white focus:outline-none text-right"
              />
              <span className="text-[10px] font-bold text-slate-400">XP</span>
              <button
                type="button"
                disabled={converting || convertibleMax < rate}
                onClick={() => handleConvert()}
                data-testid="convert-exp-btn"
                className="px-2.5 py-1 rounded-lg bg-gradient-to-b from-cyan-400 to-blue-600 border border-cyan-200/60 text-[11px] font-black text-white flex items-center gap-1 disabled:opacity-45 cursor-pointer"
              >
                <ArrowRightLeft className="w-3 h-3" />
                <span>{converting ? '...' : 'Convert'}</span>
              </button>
              {convertibleMax >= rate && (
                <button
                  type="button"
                  disabled={converting}
                  onClick={() => {
                    setConvertExpInput(convertibleMax);
                    handleConvert(convertibleMax);
                  }}
                  className="px-1.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-[10px] font-extrabold text-cyan-300 cursor-pointer"
                >
                  MAX
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Subtle Inline Status Notice */}
        <AnimatePresence>
          {feedback && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.2 }}
              className="overflow-hidden"
            >
              <div
                className={`rounded-xl px-3 py-1.5 text-xs font-bold border ${
                  feedback.type === 'success'
                    ? 'bg-emerald-500/15 border-emerald-400/40 text-emerald-200'
                    : 'bg-rose-500/15 border-rose-400/40 text-rose-200'
                }`}
              >
                {feedback.message}
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Horizontal Milestone Track */}
        <div className="relative">
          <div className="h-1.5 w-full rounded-full bg-slate-800 border border-white/5 overflow-hidden mb-3">
            <motion.div
              className="h-full rounded-full bg-gradient-to-r from-emerald-400 via-cyan-400 to-amber-400"
              initial={{ width: 0 }}
              animate={{ width: `${progressPct}%` }}
              transition={{ duration: 0.5, ease: 'easeOut' }}
            />
          </div>

          <div className="flex items-stretch gap-2.5 overflow-x-auto pb-1">
            {rewards.map((reward) => {
              const isMerch = reward.type === 'merch';
              const isSelected = selectedCode === reward.code;
              const isAffordable = !reward.redeemed && liveStreakPoints >= reward.cost_sp;
              const frontUrl = buildMediaUrl(reward.image_front_url);
              const badgeThumbUrl = buildMediaUrl(
                reward.redeemed
                  ? reward.badge_image_url || reward.badge_locked_image_url
                  : reward.badge_locked_image_url || reward.badge_image_url
              );

              return (
                <button
                  key={reward.code}
                  type="button"
                  onClick={() => handleToggleReward(reward)}
                  data-testid={`reward-item-${reward.code}`}
                  className={`flex-shrink-0 w-[108px] rounded-xl p-2 border text-center transition-all duration-200 cursor-pointer flex flex-col items-center gap-1.5 ${
                    isSelected
                      ? 'bg-slate-800/95 border-cyan-400/80 shadow-[0_0_16px_rgba(34,211,238,0.28)]'
                      : reward.redeemed
                      ? 'bg-emerald-500/10 border-emerald-400/45'
                      : isAffordable
                      ? 'bg-amber-500/10 border-amber-400/50 hover:border-amber-300'
                      : 'bg-slate-900/85 border-white/10 hover:border-white/25'
                  }`}
                >
                  {/* Small Logo / Thumbnail */}
                  <div
                    className={`relative w-12 h-12 rounded-xl flex items-center justify-center overflow-hidden border ${
                      isMerch
                        ? 'bg-slate-950 border-white/15'
                        : reward.redeemed
                        ? 'bg-emerald-500/20 border-emerald-400/50'
                        : isAffordable
                        ? 'bg-amber-500/20 border-amber-400/50'
                        : 'bg-slate-800/90 border-white/10'
                    }`}
                  >
                    {isMerch && frontUrl ? (
                      <img
                        src={frontUrl}
                        alt={reward.name}
                        className="w-full h-full object-contain p-0.5"
                      />
                    ) : isMerch ? (
                      <Shirt className="w-6 h-6 text-amber-300" />
                    ) : badgeThumbUrl ? (
                      <img
                        src={badgeThumbUrl}
                        alt={reward.name}
                        className="w-full h-full object-contain p-0.5"
                      />
                    ) : (
                      <Award
                        className={`w-6 h-6 ${
                          reward.redeemed
                            ? 'text-emerald-300'
                            : isAffordable
                            ? 'text-amber-300'
                            : 'text-slate-400'
                        }`}
                      />
                    )}

                    {reward.redeemed && (
                      <span className="absolute -top-0.5 -right-0.5 w-4 h-4 rounded-full bg-emerald-500 flex items-center justify-center">
                        <CheckCircle2 className="w-3 h-3 text-white" />
                      </span>
                    )}
                    {isMerch && reward.has_video && (
                      <span className="absolute bottom-0.5 right-0.5 px-1 rounded bg-slate-950/90 border border-white/20 text-[8px] font-black text-cyan-300 flex items-center gap-0.5">
                        <Play className="w-2 h-2 fill-cyan-300" />
                        360°
                      </span>
                    )}
                  </div>

                  <p className="text-[11px] font-extrabold text-white leading-tight line-clamp-1 w-full">
                    {reward.name}
                  </p>
                  <p className="text-[10px] font-black text-amber-300">
                    {reward.cost_sp.toLocaleString()} SP
                  </p>
                  <p className="text-[9px] font-bold text-slate-400">
                    {reward.redeemed ? 'Claimed' : `~${reward.min_days_hint}d`}
                  </p>
                </button>
              );
            })}
          </div>
        </div>

        {/* Smooth Compact Inline Preview Box (no sudden modal popouts) */}
        <AnimatePresence mode="wait">
          {selectedReward && (
            <motion.div
              key={selectedReward.code}
              initial={{ opacity: 0, height: 0, y: 6 }}
              animate={{ opacity: 1, height: 'auto', y: 0 }}
              exit={{ opacity: 0, height: 0, y: 6 }}
              transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
              className="overflow-hidden"
            >
              <div
                data-testid="reward-preview-box"
                className="rounded-xl bg-slate-950/90 border border-white/15 p-3 flex flex-wrap sm:flex-nowrap items-center gap-3.5"
              >
                {/* Compact Merch Media Box */}
                {selectedReward.type === 'merch' ? (
                  <div className="flex flex-col items-center gap-1.5 flex-shrink-0">
                    <div className="w-40 h-40 rounded-xl bg-slate-900 border border-white/15 overflow-hidden flex items-center justify-center">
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
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <img
                          src={buildMediaUrl(
                            merchView === 'back'
                              ? selectedReward.image_back_url || selectedReward.image_front_url
                              : selectedReward.image_front_url
                          )}
                          alt={`${selectedReward.name} ${merchView}`}
                          className="w-full h-full object-contain p-1.5"
                        />
                      )}
                    </div>
                    <div className="flex items-center gap-1">
                      {selectedReward.has_video && (
                        <button
                          type="button"
                          onClick={() => setMerchView('video')}
                          className={`px-2 py-0.5 rounded text-[10px] font-bold cursor-pointer ${
                            merchView === 'video'
                              ? 'bg-cyan-500/25 text-cyan-200 border border-cyan-400/50'
                              : 'bg-slate-800 text-slate-400'
                          }`}
                        >
                          360°
                        </button>
                      )}
                      {selectedReward.image_front_url && (
                        <button
                          type="button"
                          onClick={() => setMerchView('front')}
                          className={`px-2 py-0.5 rounded text-[10px] font-bold cursor-pointer ${
                            merchView === 'front'
                              ? 'bg-cyan-500/25 text-cyan-200 border border-cyan-400/50'
                              : 'bg-slate-800 text-slate-400'
                          }`}
                        >
                          Front
                        </button>
                      )}
                      {selectedReward.image_back_url && (
                        <button
                          type="button"
                          onClick={() => setMerchView('back')}
                          className={`px-2 py-0.5 rounded text-[10px] font-bold cursor-pointer ${
                            merchView === 'back'
                              ? 'bg-cyan-500/25 text-cyan-200 border border-cyan-400/50'
                              : 'bg-slate-800 text-slate-400'
                          }`}
                        >
                          Back
                        </button>
                      )}
                    </div>
                    {!selectedReward.has_video && (
                      <span className="text-[9px] font-semibold text-slate-400">
                        360° video coming soon
                      </span>
                    )}
                  </div>
                ) : (
                  <div className="w-20 h-20 rounded-xl bg-slate-900 border border-amber-400/30 flex items-center justify-center flex-shrink-0 overflow-hidden p-1">
                    {selectedReward.badge_image_url ? (
                      <img
                        src={buildMediaUrl(selectedReward.badge_image_url)}
                        alt={selectedReward.name}
                        className="w-full h-full object-contain"
                      />
                    ) : (
                      <Award className="w-8 h-8 text-amber-300" />
                    )}
                  </div>
                )}

                {/* Details + Redeem Action */}
                <div className="flex-1 min-w-[180px] space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-black text-white">{selectedReward.name}</h3>
                      <p className="text-xs text-slate-300">{selectedReward.description}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedCode(null)}
                      aria-label="Close reward preview"
                      className="w-6 h-6 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-300 flex items-center justify-center cursor-pointer flex-shrink-0"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <span className="text-xs font-black text-amber-300">
                      Cost: {selectedReward.cost_sp.toLocaleString()} SP
                    </span>
                    <span className="text-[11px] font-semibold text-slate-400">
                      • Target: ~{selectedReward.min_days_hint} days
                    </span>
                  </div>

                  <div className="pt-1">
                    {selectedReward.redeemed ? (
                      <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-500/20 border border-emerald-400/40 text-xs font-black text-emerald-200">
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Claimed
                      </span>
                    ) : liveStreakPoints >= selectedReward.cost_sp ? (
                      <button
                        type="button"
                        disabled={redeemingCode === selectedReward.code}
                        onClick={() => handleRedeem(selectedReward)}
                        data-testid="redeem-reward-btn"
                        className="px-4 py-1.5 rounded-xl bg-gradient-to-b from-amber-300 to-orange-500 border border-amber-100 border-b-[3px] border-b-orange-900 text-xs font-black text-slate-950 disabled:opacity-50 cursor-pointer"
                      >
                        {redeemingCode === selectedReward.code
                          ? 'Claiming...'
                          : `Claim for ${selectedReward.cost_sp.toLocaleString()} SP`}
                      </button>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-800/90 border border-white/10 text-xs font-bold text-slate-300">
                        <Lock className="w-3.5 h-3.5 text-slate-400" />
                        Need {(selectedReward.cost_sp - liveStreakPoints).toLocaleString()} more SP
                      </span>
                    )}
                  </div>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Required Footer Note */}
        <p
          data-testid="rewards-footer-note"
          className="text-center text-[11px] font-black tracking-wide text-amber-300/90 pt-1 border-t border-white/10"
        >
          {footerNote}
        </p>
      </div>
    </section>
  );
}
