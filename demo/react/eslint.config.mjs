import js from '@eslint/js';
import reactHooks from 'eslint-plugin-react-hooks';
import { defineConfig } from 'eslint/config';
import tseslint from 'typescript-eslint';

export default defineConfig({
  files: [
    'src/api/**/*.{ts,tsx}',
    'src/auth/**/*.{ts,tsx}',
    'src/pwa/**/*.{ts,tsx}',
    'src/utils/istDate.ts',
    'src/utils/money.ts',
    'src/utils/imageCompression.ts',
    'src/__tests__/wave7AppRefreshAndLogout.test.tsx',
    'src/main.tsx',
    'src/components/AppShell.tsx',
    'src/components/TopBar.tsx',
    'src/components/dashboard/DashboardHeader.tsx',
    'src/components/shared/PwaPrompts.tsx',
    'src/components/shared/__tests__/PwaPrompts.test.tsx',
    'src/components/shared/Phase5WorkspaceView.tsx',
    'src/components/shared/CompanyResultView.tsx',
    'src/components/shared/InvestorProfitReviewView.tsx',
    'src/components/shared/InvestorExitPrincipalPaymentForm.tsx',
    'src/components/shared/InvestorExitLossApplicationForm.tsx',
    'src/components/shared/InvestorExitProfitPaymentForm.tsx',
    'src/components/shared/__tests__/InvestorExitPrincipalPaymentForm.test.tsx',
    'src/components/shared/__tests__/InvestorExitLossApplicationForm.test.tsx',
    'src/components/shared/InvestorProfitRepaymentForm.tsx',
    'src/components/shared/InvestorProfitFutureAdjustmentForm.tsx',
    'src/components/shared/__tests__/InvestorProfitFutureAdjustmentForm.test.tsx',
    'src/components/shared/__tests__/InvestorProfitReviewView.test.tsx',
    'src/components/shared/__tests__/InvestorProfitRepaymentForm.test.tsx',
    'src/components/shared/__tests__/Phase5WorkspaceView.test.tsx',
    'src/components/shared/Garage*.tsx',
    'src/components/shared/LabourWorkspace.tsx',
    'src/components/shared/LabourPaymentCorrection.tsx',
    'src/components/shared/__tests__/Garage*.test.tsx',
    'src/components/shared/__tests__/LabourWorkspace.test.tsx',
    'src/components/shared/__tests__/LabourPaymentCorrection.test.tsx',
  ],
  extends: [js.configs.recommended, ...tseslint.configs.recommended],
  plugins: { 'react-hooks': reactHooks },
  rules: {
    'react-hooks/rules-of-hooks': 'error',
    'react-hooks/exhaustive-deps': 'warn',
  },
});
