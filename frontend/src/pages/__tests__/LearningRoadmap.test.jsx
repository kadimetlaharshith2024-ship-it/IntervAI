import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import LearningRoadmap from '../LearningRoadmap';

vi.mock('../../api/learning', () => ({
  getTodayLearningTask: vi.fn(),
  getLearningPlan: vi.fn(),
  getLearningHistory: vi.fn(),
  getLearningPeers: vi.fn(),
  submitLearningTask: vi.fn(),
  refillBrokenStreak: vi.fn(),
  updateLearningPreferences: vi.fn(),
}));

import {
  getLearningHistory,
  getLearningPeers,
  getLearningPlan,
  getTodayLearningTask,
  refillBrokenStreak,
  submitLearningTask,
} from '../../api/learning';

function makeTask(id, pos, skillName, status = 'PENDING', score = null) {
  return {
    id,
    weakness_id: `wk-${pos}`,
    skill_id: pos,
    skill_name: skillName,
    queue_position: pos,
    step_index: 1,
    task_family: 'core_mechanism',
    subtopic_key: 'fundamentals',
    difficulty: 2,
    source: 'baseline',
    title: `${skillName} Mastery`,
    concept_brief: `Short brief on ${skillName}.`,
    prompt_text: `How does ${skillName} work reliably?`,
    expected_key_points: ['key mechanism', 'edge case'],
    status,
    attempts_count: 0,
    last_attempt_score: score,
    completed_at: status === 'COMPLETED' ? '2026-12-21T10:00:00Z' : null,
  };
}

describe('LearningRoadmap - Candy Crush Saga World', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders 20 nodes with completed stars, pulsing current day, locked nodes, and peer pins', async () => {
    const doneTask = makeTask('t-done', 1, 'Indexing', 'COMPLETED', 90);
    const activeTask = makeTask('t-curr', 2, 'Caching', 'ACTIVE', null);
    const futureTask = makeTask('t-fut', 3, 'Concurrency', 'PENDING', null);

    getTodayLearningTask.mockResolvedValue({
      has_task: true,
      task: activeTask,
      completed_today: false,
      queue_remaining: 2,
      open_weaknesses_count: 2,
      protection_notice: null,
      streak_summary: {
        exp_balance: 75,
        current_streak: 0,
        longest_streak: 4,
        streak_cycle_id: 2,
        recoverable_streak: 4,
        user_timezone: 'Asia/Kolkata',
        auto_streak_protection: true,
      },
    });
    getLearningPlan.mockResolvedValue({
      active_or_next: activeTask,
      pending_tasks: [activeTask, futureTask],
      completed_recent: [doneTask],
      weaknesses: [],
    });
    getLearningHistory.mockResolvedValue({
      streak_summary: { exp_balance: 75, current_streak: 0, recoverable_streak: 4 },
      transactions: [],
      daily_activity: [],
      badges: [],
    });
    getLearningPeers.mockResolvedValue({
      max_nodes: 20,
      current_user_day: 2,
      peers: [
        {
          label: 'Learner 1',
          initials: 'L1',
          color: '#ec4899',
          day_node: 5,
          is_milestone_node: true,
          best_score: 88,
        },
      ],
      leaderboard_by_day: {
        2: [{ label: 'Learner 1', initials: 'L1', color: '#ec4899', day_node: 5, best_score: 88 }],
      },
    });

    render(<LearningRoadmap />);

    await waitFor(() => {
      expect(screen.getByTestId('saga-node-2')).toBeInTheDocument();
    });

    // HUD & Broken Streak Refill banner appear
    expect(screen.getByTestId('hud-exp')).toHaveTextContent('75 EXP');
    expect(screen.getByTestId('banner-refill-streak')).toBeInTheDocument();

    // Node 1 completed with stars, Node 2 current, Node 3 & Node 20 locked, Peer on milestone 5
    expect(screen.getByTestId('node-stars-1')).toBeInTheDocument();
    expect(screen.getByTestId('saga-node-3')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_ALLOCATED'));
    expect(screen.getByTestId('saga-node-20')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_UNALLOCATED'));
    expect(screen.getByTestId('peer-pin-day-5')).toBeInTheDocument();

    // Clicking locked node 3 shows lock toast without opening game modal
    fireEvent.click(screen.getByTestId('saga-node-3'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Clicking unlocked current node 2 opens Chunky Modal -> Play -> Submit -> Win stars
    fireEvent.click(screen.getByTestId('saga-node-2'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText(/Level 2 · Caching/i)).toBeInTheDocument();

    // Preview Win & Fail toggle works
    fireEvent.click(screen.getByRole('button', { name: 'Fail' }));
    expect(screen.getByTestId('modal-fail-state')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Win' }));
    expect(screen.getByTestId('modal-win-state')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Live' }));

    // Play live verification flow
    fireEvent.click(screen.getByRole('button', { name: /PLAY/i }));
    const textarea = screen.getByPlaceholderText(/Write a clear 2–3 sentence explanation/i);
    fireEvent.change(textarea, {
      target: { value: 'Caching stores frequent keys in fast memory with LRU eviction edge case handling.' },
    });

    submitLearningTask.mockResolvedValueOnce({
      task_id: activeTask.id,
      attempt_id: 'att-1',
      score: 86,
      passed: true,
      task_status: 'COMPLETED',
      feedback: 'Clear explanation covering the key idea.',
      missing_points: [],
      idempotent_replay: false,
      exp_awarded: 25,
      current_streak: 1,
      longest_streak: 4,
      exp_balance: 100,
      unlocked_badges: [],
    });

    fireEvent.click(screen.getByRole('button', { name: /SUBMIT ANSWER/i }));

    await waitFor(() => {
      expect(screen.getByTestId('modal-win-state')).toBeInTheDocument();
    });
    expect(submitLearningTask).toHaveBeenCalledTimes(1);

    // Refill broken streak triggers endpoint cleanly
    refillBrokenStreak.mockResolvedValueOnce({
      streak_summary: { exp_balance: 50, current_streak: 5, recoverable_streak: 0 },
      exp_spent: 50,
      notice: 'Refilled 4-day streak using 50 EXP.',
    });
    fireEvent.click(screen.getByRole('button', { name: /NEXT LEVEL/i }));
    fireEvent.click(screen.getByTestId('banner-refill-streak'));

    await waitFor(() => {
      expect(refillBrokenStreak).toHaveBeenCalledTimes(1);
    });
  });
});
