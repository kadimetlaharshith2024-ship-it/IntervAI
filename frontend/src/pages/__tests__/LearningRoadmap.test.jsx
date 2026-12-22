import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import LearningRoadmap from '../LearningRoadmap';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ user: { full_name: 'Harshith Kadimetla', email: 'hk@example.com' } }),
}));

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

describe('LearningRoadmap - Dark Biome Saga World', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders live allocated nodes, biome banners, HK avatar, Jump button, Chunky Modal & streak refill', async () => {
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
          label: 'Ananya',
          initials: 'AN',
          color: '#ec4899',
          day_node: 5,
          is_milestone_node: true,
          best_score: 88,
        },
      ],
      leaderboard_by_day: {
        2: [{ label: 'Ananya', initials: 'AN', color: '#ec4899', day_node: 5, best_score: 88 }],
      },
    });

    render(<LearningRoadmap />);

    await waitFor(() => {
      expect(screen.getByTestId('saga-node-2')).toHaveAttribute('aria-label', expect.stringContaining('CURRENT'));
    });

    // HUD & Biome banners & Jump to Current present
    expect(screen.getByTestId('hud-exp')).toHaveTextContent('75 XP');
    expect(screen.getByText('Arrays & Hashing Valley')).toBeInTheDocument();
    expect(screen.getByText('Trees & Graph Peaks')).toBeInTheDocument();
    expect(screen.getByText('System Design Citadel')).toBeInTheDocument();
    expect(screen.getByTestId('jump-to-current')).toBeInTheDocument();
    expect(screen.getByLabelText('Player HK')).toBeInTheDocument();

    // Node 1 completed with stars, Node 3 locked, Node 20 locked, Peer on level 5
    expect(screen.getByTestId('node-stars-1')).toBeInTheDocument();
    expect(screen.getByTestId('saga-node-3')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_ALLOCATED'));
    expect(screen.getByTestId('saga-node-20')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_UNALLOCATED'));
    expect(screen.getByTestId('peer-pin-day-5')).toBeInTheDocument();

    // Locked click does not open modal
    fireEvent.click(screen.getByTestId('saga-node-3'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Open active node modal -> Preview Win & Fail -> Start Session -> Submit
    fireEvent.click(screen.getByTestId('saga-node-2'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText(/Level 2: Caching Mastery/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Fail' }));
    expect(screen.getByTestId('modal-fail-state')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Win' }));
    expect(screen.getByTestId('modal-win-state')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Session' }));

    fireEvent.click(screen.getByRole('button', { name: /START SESSION/i }));
    const textarea = screen.getByPlaceholderText(/Write a clear explanation/i);
    fireEvent.change(textarea, {
      target: { value: 'Caching keeps hot items in memory with LRU eviction edge case safety.' },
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

  it('never shows an error or empty state when backend fails or has no tasks', async () => {
    getTodayLearningTask.mockRejectedValue(new Error('Network offline'));
    getLearningPlan.mockRejectedValue(new Error('Network offline'));
    getLearningHistory.mockRejectedValue(new Error('Network offline'));
    getLearningPeers.mockRejectedValue(new Error('Network offline'));

    render(<LearningRoadmap />);

    await waitFor(() => {
      expect(screen.getByTestId('saga-node-8')).toHaveAttribute('aria-label', expect.stringContaining('CURRENT'));
    });

    expect(screen.queryByText(/Not Found/i)).not.toBeInTheDocument();
    expect(screen.getByTestId('hud-streak')).toHaveTextContent('5d Streak');
    expect(screen.getByTestId('hud-exp')).toHaveTextContent('1,240 XP');
    expect(screen.getByText(/7\/15 Cleared/i)).toBeInTheDocument();
  });
});
