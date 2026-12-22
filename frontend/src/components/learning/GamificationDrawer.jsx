import React, { useState } from 'react';
import { Award, Flame, History, ShieldCheck, Sparkles, X } from 'lucide-react';
import { updateLearningPreferences } from '../../api/learning';

export default function GamificationDrawer({
  open,
  onClose,
  historyData,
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
  const expBalance = streakSummary?.exp_balance || 0;

  const handleToggleProtection = async () => {
    if (savingPrefs) return;
    setSavingPrefs(true);
    try {
      const updated = await updateLearningPreferences({
        auto_streak_protection: !streakSummary?.auto_streak_protection,
      });
      if (onPreferencesUpdated) onPreferencesUpdated(updated);
    } finally {
      setSavingPrefs(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-950/60 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-label="Rewards, EXP Ledger and Badges"
    >
      <div className="w-full max-w-md h-full overflow-y-auto bg-gradient-to-b from-[#fffaf5] to-[#ffeaf4] border-l-4 border-amber-300 p-5 text-slate-900 shadow-2xl space-y-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-b from-amber-300 to-orange-500 border-2 border-white flex items-center justify-center text-white shadow">
              <Award className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-black text-rose-950">Trophy Shelf & EXP Bag</h2>
              <p className="text-[11px] font-bold text-rose-700">
                Auditable EXP & Streak History
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="w-9 h-9 rounded-full bg-rose-500 text-white border-2 border-white border-b-4 border-b-rose-800 flex items-center justify-center cursor-pointer"
          >
            <X className="w-4 h-4 stroke-[3]" />
          </button>
        </div>

        {/* Streak Refill Card */}
        {recoverable > 0 && (
          <div className="rounded-2xl bg-gradient-to-r from-orange-100 to-amber-100 border-2 border-orange-400 p-3.5 space-y-2 shadow-sm">
            <div className="flex items-center justify-between">
              <span className="text-xs font-black text-orange-950 flex items-center gap-1.5">
                <Flame className="w-4 h-4 text-orange-600" />
                Broken {recoverable}-Day Streak Recoverable
              </span>
              <span className="text-[11px] font-extrabold text-orange-800">Cost: 50 EXP</span>
            </div>
            <button
              type="button"
              disabled={refilling || expBalance < 50}
              onClick={onRefillStreak}
              className="w-full py-2.5 rounded-xl bg-gradient-to-b from-amber-400 to-orange-600 border-2 border-white border-b-4 border-b-orange-900 text-xs font-black text-white disabled:opacity-50 cursor-pointer"
            >
              {expBalance < 50
                ? `Need ${50 - expBalance} More EXP to Refill`
                : refilling
                ? 'Refilling Streak...'
                : 'REFILL STREAK (-50 EXP)'}
            </button>
          </div>
        )}

        {/* Protection Preference */}
        <div className="rounded-2xl bg-white/90 border-2 border-pink-200 p-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-emerald-600" />
            <div>
              <p className="text-xs font-extrabold text-slate-900">Auto EXP Streak Guard</p>
              <p className="text-[10px] font-semibold text-slate-500">
                Uses 50 EXP automatically if 1 day is missed ({streakSummary?.user_timezone || 'Asia/Kolkata'})
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={savingPrefs}
            onClick={handleToggleProtection}
            className={`px-3 py-1 rounded-full text-xs font-black border cursor-pointer ${
              streakSummary?.auto_streak_protection
                ? 'bg-emerald-500 text-white border-emerald-700'
                : 'bg-slate-200 text-slate-700 border-slate-400'
            }`}
          >
            {streakSummary?.auto_streak_protection ? 'ON' : 'OFF'}
          </button>
        </div>

        {/* Earned Badges Shelf */}
        <div className="space-y-2">
          <h3 className="text-xs font-black uppercase tracking-wider text-rose-800 flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5 text-amber-500" />
            Badges Earned ({badges.length})
          </h3>
          {badges.length === 0 ? (
            <p className="text-xs font-semibold text-slate-600 bg-white/75 border border-pink-200 rounded-2xl p-3">
              Complete daily tasks and conquer weak skills across interviews to unlock badges!
            </p>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              {badges.map((b) => (
                <div
                  key={b.id}
                  className="rounded-2xl bg-gradient-to-b from-amber-50 to-yellow-100 border-2 border-amber-300 p-2.5 shadow-xs"
                >
                  <p className="text-xs font-black text-amber-950 truncate">{b.badge_name}</p>
                  <p className="text-[10px] font-bold text-amber-800 uppercase">
                    {b.category.replace('_', ' ')}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* EXP Ledger */}
        <div className="space-y-2">
          <h3 className="text-xs font-black uppercase tracking-wider text-rose-800 flex items-center gap-1.5">
            <History className="w-3.5 h-3.5 text-sky-600" />
            EXP Ledger
          </h3>
          {transactions.length === 0 ? (
            <p className="text-xs font-semibold text-slate-600 bg-white/75 border border-pink-200 rounded-2xl p-3">
              No EXP transactions yet. Complete Day 1 to earn +25 EXP!
            </p>
          ) : (
            <div className="space-y-1.5">
              {transactions.map((tx) => (
                <div
                  key={tx.id}
                  className="flex items-center justify-between rounded-xl bg-white border border-pink-200 px-3 py-2 text-xs"
                >
                  <div className="min-w-0 pr-2">
                    <p className="font-bold text-slate-900 truncate">{tx.description}</p>
                    <p className="text-[10px] font-semibold text-slate-500">
                      Balance: {tx.balance_after} EXP
                    </p>
                  </div>
                  <span
                    className={`font-black flex-shrink-0 ${
                      tx.delta_exp >= 0 ? 'text-emerald-600' : 'text-rose-600'
                    }`}
                  >
                    {tx.delta_exp >= 0 ? `+${tx.delta_exp}` : tx.delta_exp}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
