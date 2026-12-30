import React, { useState } from 'react';
import { Award, Flame, History, Loader2, ShieldCheck, Sparkles, X } from 'lucide-react';
import { updateLearningPreferences } from '../../api/learning';

export default function GamificationDrawer({
  open,
  onClose,
  historyData,
  loading = false,
  streakSummary,
  onRefillStreak,
  refilling,
  onPreferencesUpdated,
}) {
  const [savingPrefs, setSavingPrefs] = useState(false);

  if (!open) return null;

  const transactions = historyData?.transactions || [];
  const badges = historyData?.badges || [];
  const recoverable = streakSummary?.recoverable_streak || 0;
  const expBalance = streakSummary?.exp_balance ?? 0;

  const handleToggleProtection = async () => {
    if (savingPrefs) return;
    setSavingPrefs(true);
    try {
      const updated = await updateLearningPreferences({
        auto_streak_protection: !streakSummary?.auto_streak_protection,
      });
      if (onPreferencesUpdated) onPreferencesUpdated(updated);
    } catch {
      // Non-fatal in offline demo mode
    } finally {
      setSavingPrefs(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-950/70 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="Inventory, Streak Freezes and Badges"
    >
      <div className="w-full max-w-md h-full overflow-y-auto bg-[#0F172A] border-l border-white/15 p-5 text-slate-100 shadow-2xl space-y-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-b from-amber-300 to-orange-600 border border-white/60 flex items-center justify-center text-white shadow">
              <Award className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-black text-white">Inventory & Badges</h2>
              <p className="text-[11px] font-semibold text-slate-400">
                Streak Freezes, Badges & XP Ledger
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="w-9 h-9 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-200 border border-white/15 flex items-center justify-center cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Streak Freeze / Broken Streak Refill Card */}
        {recoverable > 0 && (
          <div className="rounded-2xl bg-orange-500/15 border border-orange-400/40 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-black text-orange-200 flex items-center gap-1.5">
                <Flame className="w-4 h-4 text-orange-400" />
                Broken {recoverable}-Day Streak Recoverable
              </span>
              <span className="text-[11px] font-bold text-orange-300">50 XP</span>
            </div>
            <button
              type="button"
              disabled={refilling || expBalance < 50}
              onClick={onRefillStreak}
              className="w-full py-2.5 rounded-xl bg-gradient-to-b from-amber-400 to-orange-600 border border-amber-200/70 border-b-4 border-b-orange-950 text-xs font-black text-white disabled:opacity-50 cursor-pointer"
            >
              {expBalance < 50
                ? `Need ${50 - expBalance} More XP to Refill`
                : refilling
                ? 'Refilling Streak...'
                : 'REFILL STREAK (-50 XP)'}
            </button>
          </div>
        )}

        {/* Streak Freeze Auto-Protection */}
        <div className="rounded-2xl bg-slate-900/90 border border-white/10 p-3.5 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="w-5 h-5 text-cyan-400" />
            <div>
              <p className="text-xs font-extrabold text-white">Auto Streak Freeze (50 XP)</p>
              <p className="text-[10px] text-slate-400">
                Protects 1 missed day automatically ({streakSummary?.user_timezone || 'Asia/Kolkata'})
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={savingPrefs}
            onClick={handleToggleProtection}
            className={`px-3 py-1 rounded-full text-xs font-black border cursor-pointer ${
              streakSummary?.auto_streak_protection
                ? 'bg-emerald-500/25 text-emerald-300 border-emerald-400/50'
                : 'bg-slate-800 text-slate-400 border-slate-600'
            }`}
          >
            {streakSummary?.auto_streak_protection ? 'ON' : 'OFF'}
          </button>
        </div>

        {/* Earned Badges Shelf */}
        {loading && !historyData ? (
          <div
            data-testid="drawer-history-loading"
            className="py-10 flex flex-col items-center justify-center gap-2 text-slate-400"
          >
            <Loader2 className="w-6 h-6 text-cyan-400 animate-spin" />
            <p className="text-xs font-semibold">Loading badges & XP ledger...</p>
          </div>
        ) : (
        <>
        <div className="space-y-2">
          <h3 className="text-xs font-black uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5 text-amber-400" />
            Earned Badges ({badges.length})
          </h3>
          <div className="grid grid-cols-2 gap-2">
            {badges.map((b) => (
              <div
                key={b.id}
                className="rounded-2xl bg-slate-900/90 border border-amber-400/30 p-3 shadow-xs"
              >
                <p className="text-xs font-black text-amber-200 truncate">{b.badge_name}</p>
                <p className="text-[10px] font-bold text-slate-400 uppercase mt-0.5">
                  {String(b.category || 'ACHIEVEMENT').replace('_', ' ')}
                </p>
              </div>
            ))}
          </div>
        </div>

        {/* XP Ledger */}
        <div className="space-y-2">
          <h3 className="text-xs font-black uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
            <History className="w-3.5 h-3.5 text-cyan-400" />
            XP Transaction History
          </h3>
          {transactions.length === 0 ? (
            <p className="text-xs text-slate-400 bg-slate-900/80 border border-white/10 rounded-2xl p-3">
              Complete any active level node to record XP credits here.
            </p>
          ) : (
            <div className="space-y-1.5">
              {transactions.map((tx) => (
                <div
                  key={tx.id}
                  className="flex items-center justify-between rounded-xl bg-slate-900/80 border border-white/10 px-3 py-2 text-xs"
                >
                  <div className="min-w-0 pr-2">
                    <p className="font-bold text-slate-100 truncate">{tx.description}</p>
                    <p className="text-[10px] text-slate-400">Balance: {tx.balance_after} XP</p>
                  </div>
                  <span
                    className={`font-black flex-shrink-0 ${
                      tx.delta_exp >= 0 ? 'text-emerald-400' : 'text-rose-400'
                    }`}
                  >
                    {tx.delta_exp >= 0 ? `+${tx.delta_exp}` : tx.delta_exp}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
        </>
        )}
      </div>
    </div>
  );
}
