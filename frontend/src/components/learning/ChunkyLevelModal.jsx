import React, { useEffect, useState } from 'react';
import {
  Check,
  Clock,
  Flame,
  HeartCrack,
  Lightbulb,
  Play,
  RotateCcw,
  Send,
  Shield,
  Sparkles,
  Star,
  Target,
  Trophy,
  X,
  Zap,
} from 'lucide-react';
import { submitLearningTask } from '../../api/learning';
import { getBiomeForLevel } from './SagaMap';

const BOOSTERS = [
  {
    id: 'xp2x',
    label: '2x XP Token',
    icon: Zap,
    gradient: 'from-cyan-400 to-blue-600 border-b-blue-950',
  },
  {
    id: 'hint',
    label: 'Hint Shield',
    icon: Shield,
    gradient: 'from-violet-400 to-purple-600 border-b-purple-950',
  },
  {
    id: 'time',
    label: 'Extra Time',
    icon: Clock,
    gradient: 'from-amber-400 to-orange-600 border-b-orange-950',
  },
];

function scoreToStars(score) {
  if (score === null || score === undefined) return 0;
  if (score >= 85) return 3;
  if (score >= 70) return 2;
  if (score >= 55) return 1;
  return 0;
}

export default function ChunkyLevelModal({
  node,
  leaderboard = [],
  onClose,
  onCompleted,
}) {
  const [phase, setPhase] = useState('INTRO'); // INTRO | PLAY | WIN | FAIL
  const [previewMode, setPreviewMode] = useState(null); // null | 'WIN' | 'FAIL'
  const [selectedBoosters, setSelectedBoosters] = useState({
    xp2x: false,
    hint: true,
    time: false,
  });
  const [answer, setAnswer] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [attemptResult, setAttemptResult] = useState(null);
  const [animatedXp, setAnimatedXp] = useState(0);

  useEffect(() => {
    setPhase('INTRO');
    setPreviewMode(null);
    setAnswer('');
    setSubmitError(null);
    setAttemptResult(null);
  }, [node?.day, node?.task?.id]);

  const effectivePhase = previewMode || phase;
  const targetXpReward = attemptResult?.exp_awarded || (node?.isBoss ? 150 : 25);

  // Rolling XP counter effect when entering Win victory state
  useEffect(() => {
    if (effectivePhase !== 'WIN') {
      setAnimatedXp(0);
      return undefined;
    }
    let current = 0;
    const step = Math.max(2, Math.ceil(targetXpReward / 12));
    const timer = setInterval(() => {
      current = Math.min(targetXpReward, current + step);
      setAnimatedXp(current);
      if (current >= targetXpReward) clearInterval(timer);
    }, 35);
    return () => clearInterval(timer);
  }, [effectivePhase, targetXpReward]);

  if (!node || !node.task) return null;
  const task = node.task;
  const biome = getBiomeForLevel(node.day);
  const isCompletedTask = task.status === 'COMPLETED';

  const winStars =
    attemptResult?.score !== undefined
      ? scoreToStars(attemptResult.score)
      : isCompletedTask
      ? scoreToStars(task.last_attempt_score)
      : 3;

  const toggleBooster = (id) => {
    setSelectedBoosters((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (submitting || !answer.trim()) return;
    setSubmitting(true);
    setSubmitError(null);

    // Offline/built-in fallback curriculum nodes score locally without failing network
    if (task.isLocalMock) {
      const words = answer.trim().split(/\s+/).length;
      const passed = words >= 5;
      const mockRes = {
        task_id: task.id,
        attempt_id: `local-${Date.now()}`,
        score: passed ? 90 : 30,
        passed,
        task_status: passed ? 'COMPLETED' : 'ACTIVE',
        feedback: passed
          ? 'Strong breakdown! You clearly explained the core mechanism and edge cases.'
          : 'Write at least a few concrete sentences covering the key ideas below.',
        missing_points: passed ? [] : task.expected_key_points || [],
        exp_awarded: passed ? (node.day % 5 === 0 ? 150 : 25) : 0,
        current_streak: passed ? 6 : 5,
      };
      setAttemptResult(mockRes);
      setPreviewMode(null);
      setPhase(passed ? 'WIN' : 'FAIL');
      if (passed && onCompleted) onCompleted(mockRes);
      setSubmitting(false);
      return;
    }

    const idempotencyKey =
      typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID()
        : `task_${task.id}_${Date.now()}`;
    try {
      const result = await submitLearningTask(task.id, answer, idempotencyKey);
      setAttemptResult(result);
      setPreviewMode(null);
      if (result.passed) {
        setPhase('WIN');
        if (onCompleted) {
          onCompleted(result);
        }
      } else {
        setPhase('FAIL');
      }
    } catch (err) {
      setSubmitError(err.message || 'Unable to verify your answer right now.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/75 backdrop-blur-md"
      role="dialog"
      aria-modal="true"
      aria-labelledby="chunky-modal-title"
    >
      <div className="animate-candy-pop relative w-full max-w-[460px] rounded-[2rem] border-2 border-white/20 bg-gradient-to-b from-[#131B2E] via-[#101727] to-[#0B101D] shadow-[0_28px_70px_rgba(0,0,0,0.75),inset_0_1px_0_rgba(255,255,255,0.18)] text-slate-100">
        {/* Top Folded Ribbon Header */}
        <div className="relative -mt-6 mx-auto w-[86%]">
          <div className="py-2.5 px-5 rounded-2xl bg-gradient-to-b from-cyan-400 via-indigo-500 to-purple-700 border-2 border-white/75 border-b-[6px] border-b-purple-950 shadow-[0_12px_25px_rgba(99,102,241,0.45)] text-center">
            <span className="inline-block px-2 py-0.5 mb-0.5 rounded-full bg-slate-950/35 text-[10px] font-extrabold uppercase tracking-wider text-cyan-100">
              {biome.title}
            </span>
            <h2
              id="chunky-modal-title"
              className="text-base sm:text-lg font-black tracking-tight text-white drop-shadow"
            >
              Level {node.day}: {node.title || node.skillName}
            </h2>
          </div>
        </div>

        {/* Close 3D Button */}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close modal"
          className="absolute -top-3 -right-3 w-10 h-10 rounded-full bg-gradient-to-b from-rose-400 to-red-600 border-2 border-white border-b-[5px] border-b-red-950 text-white shadow-lg flex items-center justify-center hover:scale-105 active:translate-y-0.5 cursor-pointer"
        >
          <X className="w-5 h-5 stroke-[3]" />
        </button>

        <div className="px-5 pt-4 pb-5 space-y-4">
          {/* ================= WIN VICTORY STATE ================= */}
          {effectivePhase === 'WIN' && (
            <div className="space-y-4 text-center py-2" data-testid="modal-win-state">
              <div className="flex items-center justify-center gap-3 py-1">
                {[1, 2, 3].map((s) => (
                  <div
                    key={s}
                    style={{ animationDelay: `${(s - 1) * 120}ms` }}
                    className={`${s === 2 ? '-translate-y-2 scale-110' : ''} ${
                      s <= winStars ? 'animate-star-pop' : 'opacity-25'
                    }`}
                  >
                    <Star
                      className={`w-12 h-12 ${
                        s <= winStars
                          ? 'text-amber-300 fill-amber-400 drop-shadow-[0_0_14px_rgba(251,191,36,0.7)]'
                          : 'text-slate-600'
                      }`}
                    />
                  </div>
                ))}
              </div>
              <div className="rounded-2xl bg-emerald-500/12 border border-emerald-400/35 p-4 space-y-2">
                <p className="text-lg font-black text-emerald-200 flex items-center justify-center gap-1.5">
                  <Trophy className="w-5 h-5 text-amber-400" />
                  Level {node.day} Cleared!
                </p>
                <p className="text-xs font-medium text-slate-300">
                  {attemptResult?.feedback || '3-Star Mastery achieved cleanly.'}
                </p>
                <div className="flex items-center justify-center gap-2.5 pt-1">
                  <span className="px-3 py-1 rounded-full text-xs font-black bg-cyan-500/25 border border-cyan-400/50 text-cyan-200">
                    +{animatedXp} XP
                  </span>
                  <span className="px-3 py-1 rounded-full text-xs font-black bg-orange-500/25 border border-orange-400/50 text-orange-200 flex items-center gap-1">
                    <Flame className="w-3.5 h-3.5" />
                    {attemptResult?.current_streak || 6}d Streak
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-emerald-400 via-emerald-500 to-green-600 border-2 border-emerald-200/80 border-b-[7px] border-b-green-950 text-base font-black tracking-wide text-white shadow-[0_12px_25px_rgba(16,185,129,0.4)] hover:-translate-y-0.5 active:translate-y-1 active:border-b-[3px] cursor-pointer"
              >
                NEXT LEVEL
              </button>
            </div>
          )}

          {/* ================= FAIL / RETRY STATE ================= */}
          {effectivePhase === 'FAIL' && (
            <div className="space-y-4 text-center py-2" data-testid="modal-fail-state">
              <div className="mx-auto w-16 h-16 rounded-full bg-rose-500/20 border-2 border-rose-400/50 flex items-center justify-center shadow-[0_0_24px_rgba(244,63,94,0.3)]">
                <HeartCrack className="w-8 h-8 text-rose-400" />
              </div>
              <div className="rounded-2xl bg-rose-500/12 border border-rose-400/35 p-4 space-y-2">
                <p className="text-base font-black text-rose-200">
                  Not Quite There — Needs Review!
                </p>
                <p className="text-xs text-slate-300">
                  {attemptResult?.feedback ||
                    'Review the key concepts below and retry to keep your streak alive.'}
                </p>
                {(attemptResult?.missing_points?.length
                  ? attemptResult.missing_points
                  : task.expected_key_points || []
                ).length > 0 && (
                  <div className="flex flex-wrap gap-1.5 justify-center pt-1">
                    {(attemptResult?.missing_points?.length
                      ? attemptResult.missing_points
                      : task.expected_key_points
                    ).map((kp, i) => (
                      <span
                        key={i}
                        className="px-2.5 py-0.5 rounded-lg bg-slate-900 border border-rose-400/40 text-[11px] font-bold text-rose-200"
                      >
                        {kp}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setPreviewMode(null);
                  setPhase('PLAY');
                }}
                className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-orange-400 via-rose-500 to-red-600 border-2 border-rose-200/80 border-b-[7px] border-b-red-950 text-base font-black tracking-wide text-white shadow-lg flex items-center justify-center gap-2 hover:-translate-y-0.5 active:translate-y-1 active:border-b-[3px] cursor-pointer"
              >
                <RotateCcw className="w-5 h-5 stroke-[2.5]" />
                RETRY SESSION
              </button>
            </div>
          )}

          {/* ================= INTRO BRIEF ================= */}
          {effectivePhase === 'INTRO' && (
            <>
              {/* 3 Compact Visual Objective Tiles */}
              <div className="grid grid-cols-3 gap-2">
                <div className="rounded-2xl bg-slate-800/80 border border-white/10 p-2.5 text-center shadow-inner">
                  <Target className="w-5 h-5 text-cyan-400 mx-auto mb-1" />
                  <p className="text-[10px] font-bold text-slate-400 uppercase">Type</p>
                  <p className="text-[11px] font-black text-white">
                    {node.day % 5 === 0 ? 'AI Boss Viva' : 'Concept + Viva'}
                  </p>
                </div>
                <div className="rounded-2xl bg-slate-800/80 border border-white/10 p-2.5 text-center shadow-inner">
                  <Lightbulb className="w-5 h-5 text-amber-400 mx-auto mb-1" />
                  <p className="text-[10px] font-bold text-slate-400 uppercase">Target</p>
                  <p className="text-[11px] font-black text-white">
                    {(task.expected_key_points || []).length || 3} Key Ideas
                  </p>
                </div>
                <div className="rounded-2xl bg-slate-800/80 border border-white/10 p-2.5 text-center shadow-inner">
                  <Sparkles className="w-5 h-5 text-emerald-400 mx-auto mb-1" />
                  <p className="text-[10px] font-bold text-slate-400 uppercase">Reward</p>
                  <p className="text-[11px] font-black text-emerald-300">
                    +{node.day % 5 === 0 ? 150 : 25} XP & 3★
                  </p>
                </div>
              </div>

              {/* 3 Toggleable Pre-Session Booster Slots */}
              <div className="rounded-2xl bg-slate-900/75 border border-white/10 p-3">
                <p className="text-[10px] font-black uppercase tracking-wider text-slate-400 text-center mb-2.5">
                  Pre-Session Boosters
                </p>
                <div className="flex items-center justify-around">
                  {BOOSTERS.map((b) => {
                    const Icon = b.icon;
                    const active = !!selectedBoosters[b.id];
                    return (
                      <button
                        key={b.id}
                        type="button"
                        onClick={() => toggleBooster(b.id)}
                        className="flex flex-col items-center gap-1.5 cursor-pointer group"
                      >
                        <span
                          className={`relative w-12 h-12 rounded-full bg-gradient-to-b ${b.gradient} border-2 border-white/75 border-b-4 flex items-center justify-center text-white shadow-md transition-transform group-hover:scale-105 active:translate-y-0.5 ${
                            active ? 'ring-2 ring-emerald-400 ring-offset-2 ring-offset-slate-900' : 'opacity-70'
                          }`}
                        >
                          <Icon className="w-5 h-5" />
                          {active && (
                            <span className="absolute -bottom-1 -right-1 w-5 h-5 rounded-full bg-emerald-500 border-2 border-slate-900 flex items-center justify-center">
                              <Check className="w-3 h-3 text-white stroke-[3]" />
                            </span>
                          )}
                        </span>
                        <span className="text-[10px] font-bold text-slate-300">{b.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Mini Peer Leaderboard */}
              {leaderboard.length > 0 && (
                <div className="rounded-2xl bg-slate-900/75 border border-white/10 p-3 space-y-1.5">
                  <p className="text-[10px] font-black uppercase tracking-wider text-amber-300 px-1">
                    Level {node.day} Peer Leaderboard
                  </p>
                  {leaderboard.slice(0, 3).map((peer, idx) => (
                    <div
                      key={`${peer.label}-${idx}`}
                      className="flex items-center justify-between px-2.5 py-1.5 rounded-xl bg-slate-800/80 border border-white/5 text-xs"
                    >
                      <div className="flex items-center gap-2">
                        <span className="text-[10px] font-black text-slate-400 w-3">#{idx + 1}</span>
                        <span
                          className="w-6 h-6 rounded-full text-white text-[10px] font-black flex items-center justify-center"
                          style={{ backgroundColor: peer.color }}
                        >
                          {peer.initials}
                        </span>
                        <span className="font-bold text-slate-100">{peer.label}</span>
                      </div>
                      <span className="text-amber-300 font-black">{peer.best_score} pts</span>
                    </div>
                  ))}
                </div>
              )}

              {/* Chunky 3D Glossy Emerald START SESSION CTA */}
              {isCompletedTask ? (
                <div className="rounded-2xl bg-emerald-500/15 border border-emerald-400/40 p-3 text-center space-y-1">
                  <p className="text-xs font-black text-emerald-300">
                    Already Cleared • Best Score {task.last_attempt_score ?? 92}
                  </p>
                  <p className="text-[11px] text-slate-300">{task.prompt_text}</p>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => setPhase('PLAY')}
                  className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-emerald-400 via-emerald-500 to-green-600 border-2 border-emerald-200/80 border-b-[7px] border-b-green-950 text-base font-black tracking-wider text-white shadow-[0_12px_28px_rgba(16,185,129,0.45)] flex items-center justify-center gap-2 hover:-translate-y-0.5 active:translate-y-1 active:border-b-[3px] cursor-pointer"
                >
                  <Play className="w-5 h-5 fill-white" />
                  START SESSION
                </button>
              )}
            </>
          )}

          {/* ================= PLAY WORKSPACE ================= */}
          {effectivePhase === 'PLAY' && (
            <form onSubmit={handleSubmit} className="space-y-3" data-testid="modal-play-form">
              <div className="rounded-2xl bg-slate-900/90 border border-white/10 p-3 text-xs text-slate-300">
                <span className="block text-[10px] font-black uppercase text-cyan-300 mb-0.5">
                  Concept Refresher
                </span>
                {task.concept_brief}
              </div>

              {selectedBoosters.hint && (task.expected_key_points || []).length > 0 && (
                <div className="rounded-2xl bg-violet-500/15 border border-violet-400/35 p-2.5">
                  <span className="block text-[10px] font-black uppercase text-violet-300 mb-1">
                    Hint Shield Key Points
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {task.expected_key_points.map((kp, idx) => (
                      <span
                        key={idx}
                        className="px-2 py-0.5 rounded-lg bg-slate-950/70 border border-violet-400/30 text-[11px] font-bold text-violet-200"
                      >
                        {kp}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="rounded-2xl bg-slate-800/90 border border-cyan-400/35 p-3.5">
                <span className="block text-[10px] font-black uppercase tracking-wider text-cyan-300 mb-1">
                  3–5 Min Verification Challenge
                </span>
                <p className="text-sm font-bold text-white leading-snug">{task.prompt_text}</p>
              </div>

              <textarea
                rows={4}
                value={answer}
                onChange={(e) => setAnswer(e.target.value)}
                placeholder="Write a clear explanation covering key concepts in your own words..."
                className="w-full rounded-2xl border border-slate-600 bg-slate-950/90 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-400"
                required
              />

              {submitError && (
                <p className="text-xs font-bold text-rose-300 bg-rose-500/20 border border-rose-400/40 rounded-xl px-3 py-2">
                  {submitError}
                </p>
              )}

              <button
                type="submit"
                disabled={submitting || !answer.trim()}
                className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-emerald-400 via-emerald-500 to-green-600 border-2 border-emerald-200/80 border-b-[7px] border-b-green-950 text-base font-black text-white shadow-lg flex items-center justify-center gap-2 disabled:opacity-50 hover:-translate-y-0.5 active:translate-y-1 active:border-b-[3px] cursor-pointer"
              >
                <Send className="w-4 h-4" />
                {submitting ? 'Verifying...' : 'SUBMIT ANSWER'}
              </button>
            </form>
          )}

          {/* Subtle Footer State Switcher (Live / Win / Fail) */}
          <div className="pt-2 border-t border-white/10 flex items-center justify-between text-[11px] text-slate-400">
            <span>Preview Win / Fail State:</span>
            <div className="flex items-center gap-1">
              {[
                { key: null, label: 'Session' },
                { key: 'WIN', label: 'Win' },
                { key: 'FAIL', label: 'Fail' },
              ].map((opt) => (
                <button
                  key={String(opt.key)}
                  type="button"
                  onClick={() => setPreviewMode(opt.key)}
                  className={`px-2 py-0.5 rounded-lg font-bold cursor-pointer transition-colors ${
                    previewMode === opt.key
                      ? 'bg-cyan-500 text-slate-950'
                      : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
