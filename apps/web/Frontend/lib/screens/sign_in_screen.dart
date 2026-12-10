import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import '../widgets/mobile.dart';

class SignInScreen extends StatefulWidget {
  const SignInScreen({super.key});

  @override
  State<SignInScreen> createState() => _SignInScreenState();
}

class _SignInScreenState extends State<SignInScreen> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _name = TextEditingController();
  bool _remember = true;
  bool _busy = false;
  bool _registering = false;
  bool _obscurePassword = true;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    _name.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final s = context.read<AppState>();
    final email = _email.text.trim();
    final password = _password.text;
    if (email.isEmpty || !email.contains('@')) {
      return setState(() => _error = 'Enter a valid email address.');
    }
    if (password.isEmpty) {
      return setState(() => _error = 'Enter your password.');
    }
    if (_registering) {
      if (_name.text.trim().isEmpty) {
        return setState(() => _error = 'Enter your name.');
      }
      if (password.length < 8) {
        return setState(() => _error = 'Use at least 8 characters for your password.');
      }
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (_registering) {
        await s.register(_name.text.trim(), email, password);
      } else {
        await s.signIn(email, password, remember: _remember);
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final s = context.watch<AppState>();
    return Scaffold(
      backgroundColor: z.surface,
      body: LayoutBuilder(builder: (context, c) {
        if (c.maxWidth < mobileBreakpoint) return _buildMobile(context, s);
        final wide = c.maxWidth >= 960;
        final hero = _Hero(wide: wide);
        final form = _buildForm(context, s);
        if (!wide) {
          return SingleChildScrollView(child: Column(children: [hero, form]));
        }
        return Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Expanded(flex: 5, child: hero),
            Expanded(flex: 5, child: form),
          ],
        );
      }),
    );
  }

  Widget _buildMobile(BuildContext context, AppState s) {
    final z = context.z;
    return Container(
      color: z.bg,
      child: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 28, 20, 24),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Center(
                    child: Image.asset(
                      Theme.of(context).brightness == Brightness.dark
                          ? 'assets/images/logo_light.png'
                          : 'assets/images/logo.png',
                      width: 170,
                      fit: BoxFit.contain,
                      filterQuality: FilterQuality.medium,
                      errorBuilder: (_, __, ___) => Text('PipeMind', style: heading(26, color: z.text)),
                    ),
                  ),
                  const SizedBox(height: 10),
                  Text(
                    'Intelligent data analytics and automated machine learning for any dataset.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: z.textMuted, fontSize: 13.5, height: 1.45),
                  ),
                  const SizedBox(height: 24),
                  ZCard(child: _authFields(context, s)),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildForm(BuildContext context, AppState s) {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(36),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: _authFields(context, s),
        ),
      ),
    );
  }

  Widget _authFields(BuildContext context, AppState s) {
    final z = context.z;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Wrap(
          spacing: 12,
          runSpacing: 8,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(_registering ? 'Create account' : 'Sign in', style: heading(26, color: z.text)),
            _ApiStatusChip(healthy: s.apiHealthy),
          ],
        ),
        const SizedBox(height: 6),
        Text(
          _registering
              ? 'Create a PipeMind workspace to upload datasets, explore patterns, and train ML models.'
              : 'Sign in to access your datasets, AI Copilot, AutoML experiments, and reports.',
          style: TextStyle(color: z.textMuted, fontSize: 13.5, height: 1.45),
        ),
        if (s.sessionExpired) ...[
          const SizedBox(height: 16),
          const ErrorBanner('Your previous session expired. Sign in again to continue.', tone: Tone.warn),
        ],
        if (_error != null) ...[
          const SizedBox(height: 16),
          ErrorBanner(_error!),
        ],
        const SizedBox(height: 20),
        if (_registering) ...[
          ZTextField(
            label: 'Full name',
            hint: 'Dr. Alex Rivera',
            controller: _name,
            prefixIcon: Icons.person_outline_rounded,
            enabled: !_busy,
          ),
          const SizedBox(height: 14),
        ],
        ZTextField(
          label: 'Email',
          hint: 'you@organization.org',
          controller: _email,
          keyboardType: TextInputType.emailAddress,
          prefixIcon: Icons.mail_outline_rounded,
          enabled: !_busy,
        ),
        const SizedBox(height: 14),
        ZTextField(
          label: 'Password',
          hint: _registering ? 'Minimum 8 characters' : 'Enter password',
          controller: _password,
          obscure: _obscurePassword,
          prefixIcon: Icons.lock_outline_rounded,
          enabled: !_busy,
          onSubmitted: (_) => _submit(),
          suffix: IconButton(
            tooltip: _obscurePassword ? 'Show password' : 'Hide password',
            icon: Icon(
              _obscurePassword ? Icons.visibility_outlined : Icons.visibility_off_outlined,
              size: 18,
              color: z.textMuted,
            ),
            onPressed: () => setState(() => _obscurePassword = !_obscurePassword),
          ),
        ),
        if (!_registering) ...[
          const SizedBox(height: 12),
          InkWell(
            borderRadius: BorderRadius.circular(ZRadii.xs),
            onTap: _busy ? null : () => setState(() => _remember = !_remember),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Checkbox(
                  value: _remember,
                  onChanged: _busy ? null : (v) => setState(() => _remember = v ?? true),
                ),
                Flexible(child: Text('Keep me signed in on this device', style: TextStyle(color: z.textSecondary, fontSize: 13.5))),
              ],
            ),
          ),
        ],
        const SizedBox(height: 20),
        ZButton(
          label: _registering ? 'Create workspace account' : 'Sign in',
          icon: _registering ? Icons.person_add_alt_1_rounded : Icons.login_rounded,
          loading: _busy,
          expand: true,
          height: 46,
          onPressed: _submit,
        ),
        const SizedBox(height: 18),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          alignment: WrapAlignment.center,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              _registering ? 'Already have an account? ' : 'New to PipeMind? ',
              style: TextStyle(color: z.textMuted, fontSize: 13.5),
            ),
            ZLink(
              _registering ? 'Sign in' : 'Create account',
              size: 13.5,
              onTap: _busy
                  ? null
                  : () => setState(() {
                        _registering = !_registering;
                        _error = null;
                      }),
            ),
          ],
        ),
      ],
    );
  }
}

class _ApiStatusChip extends StatelessWidget {
  const _ApiStatusChip({this.healthy});
  final bool? healthy;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    final (label, color) = switch (healthy) {
      true => ('API online', z.successFg),
      false => ('API offline', z.errorFg),
      null => ('Checking API', z.textMuted),
    };
    return Tooltip(
      message: healthy == false ? 'Cannot reach PipeMind backend server' : 'Backend connectivity status',
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: z.surface2,
          borderRadius: BorderRadius.circular(ZRadii.full),
          border: Border.all(color: z.border),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Container(width: 7, height: 7, decoration: BoxDecoration(color: color, shape: BoxShape.circle)),
          const SizedBox(width: 6),
          Text(label, style: TextStyle(color: z.textSecondary, fontSize: 12, fontWeight: FontWeight.w600)),
        ]),
      ),
    );
  }
}

class _Hero extends StatelessWidget {
  const _Hero({required this.wide});
  final bool wide;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Container(
      color: z.hero,
      padding: EdgeInsets.symmetric(horizontal: wide ? 48 : 32, vertical: wide ? 48 : 32),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: wide ? MainAxisAlignment.spaceBetween : MainAxisAlignment.start,
        children: [
          Row(children: [
            Image.asset(
              'assets/images/logo_light.png',
              height: 36,
              fit: BoxFit.contain,
              errorBuilder: (_, __, ___) => Text('PipeMind', style: heading(22, color: z.heroText)),
            ),
            const Spacer(),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
              decoration: BoxDecoration(
                color: z.heroSoft,
                borderRadius: BorderRadius.circular(ZRadii.full),
                border: Border.all(color: z.heroBorder),
              ),
              child: Text('AI Data Science Workspace', style: TextStyle(color: z.heroTextMuted, fontSize: 12, fontWeight: FontWeight.w500)),
            ),
          ]),
          SizedBox(height: wide ? 36 : 24),
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'From raw datasets to validated models in one workspace.',
                style: heading(wide ? 32 : 24, color: z.heroText),
              ),
              const SizedBox(height: 14),
              Text(
                'PipeMind adapts automatically to structured data across finance, healthcare, engineering, research, operations, and beyond.',
                style: TextStyle(color: z.heroTextMuted, fontSize: 15, height: 1.55),
              ),
              const SizedBox(height: 28),
              const _FeatureBullet(
                icon: Icons.table_chart_outlined,
                title: 'Schema & Quality Intelligence',
                body: 'Profile columns, distributions, outliers, and cleaning transformations safely.',
              ),
              const SizedBox(height: 16),
              const _FeatureBullet(
                icon: Icons.auto_awesome_outlined,
                title: 'AI Copilot with Full Context',
                body: 'Grounded multi-turn analysis with code blocks, tables, and mathematical explanations.',
              ),
              const SizedBox(height: 16),
              const _FeatureBullet(
                icon: Icons.model_training_outlined,
                title: 'Sandboxed AutoML & Forecasting',
                body: 'Train, evaluate, compare, and export production-ready models with full audit trails.',
              ),
            ],
          ),
          if (wide)
            Text(
              'Material Design 3 · End-to-End Encrypted Transport',
              style: TextStyle(color: z.heroTextMuted.withValues(alpha: 0.7), fontSize: 12),
            ),
        ],
      ),
    );
  }
}

class _FeatureBullet extends StatelessWidget {
  const _FeatureBullet({required this.icon, required this.title, required this.body});
  final IconData icon;
  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    final z = context.z;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: 36,
          height: 36,
          decoration: BoxDecoration(
            color: z.heroIconBg,
            borderRadius: BorderRadius.circular(ZRadii.md),
            border: Border.all(color: z.heroBorder),
          ),
          child: Icon(icon, size: 18, color: z.heroIconFg),
        ),
        const SizedBox(width: 14),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: TextStyle(color: z.heroText, fontSize: 14.5, fontWeight: FontWeight.w600)),
              const SizedBox(height: 3),
              Text(body, style: TextStyle(color: z.heroTextMuted, fontSize: 13, height: 1.4)),
            ],
          ),
        ),
      ],
    );
  }
}
