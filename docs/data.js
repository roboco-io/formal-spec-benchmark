const trials = [
  {
    "cli": "codex",
    "model": "GPT-6 Luna",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "gpt-6-luna-low-smt",
    "passes": [
      true
    ],
    "firstSeconds": 6.19,
    "firstTokens": 95,
    "seconds": 6.19,
    "tokens": 95
  },
  {
    "cli": "codex",
    "model": "GPT-6 Luna",
    "effort": "low",
    "language": "TLA+",
    "path": "gpt-6-luna-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 5.79,
    "firstTokens": 88,
    "seconds": 5.79,
    "tokens": 88
  },
  {
    "cli": "codex",
    "model": "GPT-6 Luna",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "gpt-6-luna-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 8.71,
    "firstTokens": 231,
    "seconds": 8.71,
    "tokens": 231
  },
  {
    "cli": "codex",
    "model": "GPT-6 Luna",
    "effort": "high",
    "language": "TLA+",
    "path": "gpt-6-luna-high-tla",
    "passes": [
      false,
      true
    ],
    "firstSeconds": 7.87,
    "firstTokens": 161,
    "seconds": 15.23,
    "tokens": 314
  },
  {
    "cli": "codex",
    "model": "GPT-6 Sol",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "gpt-6-sol-low-smt",
    "passes": [
      false,
      false,
      true
    ],
    "firstSeconds": 5.93,
    "firstTokens": 93,
    "seconds": 22.97,
    "tokens": 547
  },
  {
    "cli": "codex",
    "model": "GPT-6 Sol",
    "effort": "low",
    "language": "TLA+",
    "path": "gpt-6-sol-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 6.3,
    "firstTokens": 88,
    "seconds": 6.3,
    "tokens": 88
  },
  {
    "cli": "codex",
    "model": "GPT-6 Sol",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "gpt-6-sol-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 13.61,
    "firstTokens": 523,
    "seconds": 13.61,
    "tokens": 523
  },
  {
    "cli": "codex",
    "model": "GPT-6 Sol",
    "effort": "high",
    "language": "TLA+",
    "path": "gpt-6-sol-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 6.98,
    "firstTokens": 150,
    "seconds": 6.98,
    "tokens": 150
  },
  {
    "cli": "codex",
    "model": "GPT-6.2 Astra",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "gpt-6.2-astra-low-smt",
    "passes": [
      true
    ],
    "firstSeconds": 7.52,
    "firstTokens": 105,
    "seconds": 7.52,
    "tokens": 105
  },
  {
    "cli": "codex",
    "model": "GPT-6.2 Astra",
    "effort": "low",
    "language": "TLA+",
    "path": "gpt-6.2-astra-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 8.86,
    "firstTokens": 89,
    "seconds": 8.86,
    "tokens": 89
  },
  {
    "cli": "codex",
    "model": "GPT-6.2 Astra",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "gpt-6.2-astra-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 7.65,
    "firstTokens": 105,
    "seconds": 7.65,
    "tokens": 105
  },
  {
    "cli": "codex",
    "model": "GPT-6.2 Astra",
    "effort": "high",
    "language": "TLA+",
    "path": "gpt-6.2-astra-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 8.37,
    "firstTokens": 112,
    "seconds": 8.37,
    "tokens": 112
  },
  {
    "cli": "agy",
    "model": "Gemini Neon",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "gemini-4-neon-low-smt",
    "passes": [
      true
    ],
    "firstSeconds": 13.44,
    "firstTokens": 827,
    "seconds": 13.44,
    "tokens": 827
  },
  {
    "cli": "agy",
    "model": "Gemini Neon",
    "effort": "low",
    "language": "TLA+",
    "path": "gemini-4-neon-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 12.25,
    "firstTokens": 648,
    "seconds": 12.25,
    "tokens": 648
  },
  {
    "cli": "agy",
    "model": "Gemini Neon",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "gemini-4-neon-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 20.94,
    "firstTokens": 2023,
    "seconds": 20.94,
    "tokens": 2023
  },
  {
    "cli": "agy",
    "model": "Gemini Neon",
    "effort": "high",
    "language": "TLA+",
    "path": "gemini-4-neon-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 17.55,
    "firstTokens": 1621,
    "seconds": 17.55,
    "tokens": 1621
  },
  {
    "cli": "agy",
    "model": "Gemini Carbon",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "gemini-4-carbon-low-smt",
    "passes": [
      true
    ],
    "firstSeconds": 9.72,
    "firstTokens": 89,
    "seconds": 9.72,
    "tokens": 89
  },
  {
    "cli": "agy",
    "model": "Gemini Carbon",
    "effort": "low",
    "language": "TLA+",
    "path": "gemini-4-carbon-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 8.85,
    "firstTokens": 84,
    "seconds": 8.85,
    "tokens": 84
  },
  {
    "cli": "agy",
    "model": "Gemini Carbon",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "gemini-4-carbon-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 58.22,
    "firstTokens": 6188,
    "seconds": 58.22,
    "tokens": 6188
  },
  {
    "cli": "agy",
    "model": "Gemini Carbon",
    "effort": "high",
    "language": "TLA+",
    "path": "gemini-4-carbon-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 79.63,
    "firstTokens": 7491,
    "seconds": 79.63,
    "tokens": 7491
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.5",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "claude-sonnet-5-5-low-smt",
    "passes": [
      true
    ],
    "firstSeconds": 10.69,
    "firstTokens": 680,
    "seconds": 10.69,
    "tokens": 680
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.5",
    "effort": "low",
    "language": "TLA+",
    "path": "claude-sonnet-5-5-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 9.5,
    "firstTokens": 447,
    "seconds": 9.5,
    "tokens": 447
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.5",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "claude-sonnet-5-5-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 10.74,
    "firstTokens": 705,
    "seconds": 10.74,
    "tokens": 705
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.5",
    "effort": "high",
    "language": "TLA+",
    "path": "claude-sonnet-5-5-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 8.07,
    "firstTokens": 403,
    "seconds": 8.07,
    "tokens": 403
  },
  {
    "cli": "claude",
    "model": "Claude Opus 5.5",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "claude-opus-5-5-low-smt",
    "passes": [
      true
    ],
    "firstSeconds": 6.99,
    "firstTokens": 137,
    "seconds": 6.99,
    "tokens": 137
  },
  {
    "cli": "claude",
    "model": "Claude Opus 5.5",
    "effort": "low",
    "language": "TLA+",
    "path": "claude-opus-5-5-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 7.2,
    "firstTokens": 198,
    "seconds": 7.2,
    "tokens": 198
  },
  {
    "cli": "claude",
    "model": "Claude Opus 5.5",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "claude-opus-5-5-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 8.26,
    "firstTokens": 298,
    "seconds": 8.26,
    "tokens": 298
  },
  {
    "cli": "claude",
    "model": "Claude Opus 5.5",
    "effort": "high",
    "language": "TLA+",
    "path": "claude-opus-5-5-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 7.65,
    "firstTokens": 333,
    "seconds": 7.65,
    "tokens": 333
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.6",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "claude-sonnet-5-6-low-smt",
    "passes": [
      true
    ],
    "firstSeconds": 7.43,
    "firstTokens": 137,
    "seconds": 7.43,
    "tokens": 137
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.6",
    "effort": "low",
    "language": "TLA+",
    "path": "claude-sonnet-5-6-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 6.17,
    "firstTokens": 172,
    "seconds": 6.17,
    "tokens": 172
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.6",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "claude-sonnet-5-6-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 7.87,
    "firstTokens": 305,
    "seconds": 7.87,
    "tokens": 305
  },
  {
    "cli": "claude",
    "model": "Claude Sonnet 5.6",
    "effort": "high",
    "language": "TLA+",
    "path": "claude-sonnet-5-6-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 7.52,
    "firstTokens": 329,
    "seconds": 7.52,
    "tokens": 329
  },
  {
    "cli": "claude",
    "model": "Claude Fable 5.2",
    "effort": "low",
    "language": "SMT-LIB",
    "path": "claude-fable-5-2-low-smt",
    "passes": [
      false,
      true
    ],
    "firstSeconds": 7.57,
    "firstTokens": 144,
    "seconds": 16.68,
    "tokens": 556
  },
  {
    "cli": "claude",
    "model": "Claude Fable 5.2",
    "effort": "low",
    "language": "TLA+",
    "path": "claude-fable-5-2-low-tla",
    "passes": [
      true
    ],
    "firstSeconds": 7.24,
    "firstTokens": 174,
    "seconds": 7.24,
    "tokens": 174
  },
  {
    "cli": "claude",
    "model": "Claude Fable 5.2",
    "effort": "high",
    "language": "SMT-LIB",
    "path": "claude-fable-5-2-high-smt",
    "passes": [
      true
    ],
    "firstSeconds": 11.73,
    "firstTokens": 734,
    "seconds": 11.73,
    "tokens": 734
  },
  {
    "cli": "claude",
    "model": "Claude Fable 5.2",
    "effort": "high",
    "language": "TLA+",
    "path": "claude-fable-5-2-high-tla",
    "passes": [
      true
    ],
    "firstSeconds": 10.34,
    "firstTokens": 577,
    "seconds": 10.34,
    "tokens": 577
  }
];
