import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../core/app_state.dart';
import '../core/format.dart';
import '../core/theme.dart';
import '../models/models.dart';
import '../widgets/common.dart';
import '../widgets/mobile.dart';
import '../widgets/shell.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  late final TextEditingController _search;

  @override
  void initState() {
    super.initState();
    _search = TextEditingController(text: context.read<AppState>().searchQuery);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<AppState>().refreshWorkspace();
    });
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final z = context.z;
    final mobile = isMobileLayout(context);
    final firstName = s.user?.firstName ?? 'there';
    final title = '${greeting()}, $firstName';
    final query = s.searchQuery.trim().toLowerCase();
    final body = PageBody(
      padding: mobile ? EdgeInsets.zero : const EdgeInsets.fromLTRB(28, 24, 28, 36),
      children: [
        if (mobile)
          ZTextField(label: 'Search datasets and models', controller: _search, prefixIcon: Icons.search_rounded, onChanged: s.setSearch),
        if (query.isNotEmpty) _searchResults(s, query),
        ZCard(
          color: z.hero,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Turn Your Data Into Intelligent Models', style: heading(mobile ? 30 : 40, color: z.heroText)),
            const SizedBox(height: 12),
            Text(
              'Upload any dataset and let PipeMind automatically analyze, train, evaluate, and optimize machine learning models.',
              style: TextStyle(color: z.heroTextMuted, fontSize: 15, height: 1.55),
            ),
            const SizedBox(height: 20),
            Wrap(spacing: 12, runSpacing: 10, children: [
              ZButton(label: 'Start New Experiment', icon: Icons.science_outlined, onPressed: () => s.openExperiments()),
              ZButton(label: 'View Trained Models', style: ZButtonStyle.outline, onPressed: () => s.go(AppRoute.models)),
            ]),
          ]),
        ),
        LayoutBuilder(builder: (context, width) {
          final cards = [
            _feature(
              'AutoML Experiments',
              'Build machine learning models automatically using intelligent dataset assessment, experiment planning, training, and evaluation.',
              Icons.science_outlined,
              const ['Dataset assessment', 'Task detection', 'Feature engineering', 'Model selection', 'Hyperparameter optimization', 'Model evaluation'],
              'Start Experiment',
              () => s.openExperiments(),
            ),
            _feature(
              'Trained Models',
              'Manage your trained models, compare their performance, inspect evaluation results, and export production-ready artifacts.',
              Icons.model_training_outlined,
              const ['Saved models', 'Performance metrics', 'Model comparison', 'Model versions', 'Model export', 'Model validation'],
              'Explore Models',
              () => s.go(AppRoute.models),
            ),
          ];
          if (width.maxWidth < 680) {
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [cards[0], const SizedBox(height: 14), cards[1]]);
          }
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(child: cards[0]), const SizedBox(width: 14), Expanded(child: cards[1]),
          ]);
        }),
        const SectionHeader('Workspace statistics'),
        KpiGrid(children: [
          KpiTile(label: 'Total Experiments', value: fmtInt(s.overviewLoaded ? s.experiments.length : null), caption: 'Training runs'),
          KpiTile(label: 'Completed Experiments', value: fmtInt(s.overviewLoaded ? s.experiments.where((e) => e.status == 'Completed').length : null), caption: 'Finished runs'),
          KpiTile(label: 'Trained Models', value: fmtInt(s.overviewLoaded ? s.models.length : null), caption: 'Model registry'),
          KpiTile(label: 'Datasets Uploaded', value: fmtInt(s.datasetsLoaded && s.datasetsError == null ? s.datasets.length : null), caption: 'Workspace datasets'),
        ]),
        if (s.datasetsError != null) ErrorBanner(s.datasetsError!, onRetry: s.refreshDatasets),
        _recentExperiments(s),
        _workflow(s),
      ],
    );

    return AppShell(
      breadcrumb: 'Workspace',
      title: title,
      actions: [
        ZButton(label: 'New Experiment', icon: Icons.add_rounded, onPressed: () => s.openExperiments()),
      ],
      mobile: MobileChrome(
        title: 'Home',
        subtitle: title,
        actions: [
          const WorkspaceNotifications(),
          MobileIconButton(icon: Icons.add_rounded, label: 'New Experiment', onPressed: () => s.openExperiments()),
        ],
        tabBar: true,
        body: body,
      ),
      child: body,
    );
  }

  Widget _feature(String title, String description, IconData icon, List<String> capabilities, String action, VoidCallback open) {
    final z = context.z;
    return ZCard(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Icon(icon, color: z.link, size: 26),
      const SizedBox(height: 12),
      SectionHeader(title, subtitle: description),
      const SizedBox(height: 14),
      Wrap(spacing: 8, runSpacing: 8, children: [for (final capability in capabilities) Tag(capability)]),
      const SizedBox(height: 16),
      ZButton(label: action, style: ZButtonStyle.outline, onPressed: open),
    ]));
  }

  Widget _searchResults(AppState s, String query) {
    final datasets = s.datasets.where((d) => '${d.name} ${d.originalFileName}'.toLowerCase().contains(query)).take(6).toList();
    final models = s.models.where((m) => '${m.modelName} ${m.algorithm} ${m.taskType ?? ''}'.toLowerCase().contains(query)).take(6).toList();
    return ZCard(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const SectionHeader('Search results'),
      if (s.datasetsLoading || s.overviewLoading) const LinearProgressIndicator(),
      if (s.datasetsError != null || s.overviewError != null) const Text('Some results could not be loaded.'),
      if (datasets.isEmpty && models.isEmpty && !s.datasetsLoading && !s.overviewLoading && s.datasetsError == null && s.overviewError == null)
        const Text('No matching datasets or models.'),
      for (final d in datasets)
        ListTile(
          leading: const Icon(Icons.dataset_outlined),
          title: Text(d.name),
          subtitle: Text(d.originalFileName),
          onTap: () async {
            try {
              await s.openDataset(d.id, goTo: AppRoute.profile);
            } on ApiException catch (e) {
              if (mounted) toast(context, e.message, error: true);
            }
          },
        ),
      for (final m in models)
        ListTile(
          leading: const Icon(Icons.model_training_outlined),
          title: Text(m.modelName),
          subtitle: Text(m.algorithm),
          onTap: () => s.openModel(m.id),
        ),
    ]));
  }

  Widget _recentExperiments(AppState s) {
    final datasets = {for (final d in s.datasets) d.id: d.name};
    final selectedModels = {
      for (final model in s.models.reversed)
        if (model.isSelected) model.experimentId: model,
    };
    return ZCard(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const SectionHeader('Recent Experiments'),
      const SizedBox(height: 12),
      if (s.overviewLoading && !s.overviewLoaded)
        const LinearProgressIndicator()
      else if (s.overviewError != null)
        ErrorBanner(s.overviewError!, onRetry: s.refreshOverviewSummaries)
      else if (!s.overviewLoaded)
        const Text('Experiment data is unavailable.')
      else if (s.experiments.isEmpty)
        EmptyState(
          icon: Icons.science_outlined,
          title: 'Start your first experiment',
          message: 'Choose a dataset and describe what you want the model to learn.',
          action: ZButton(label: 'New Experiment', onPressed: () => s.openExperiments()),
        )
      else
        for (final e in s.experiments.take(6)) ...[
          const Divider(),
          _experimentRow(s, e, datasets[e.datasetId], selectedModels[e.id]),
        ],
    ]));
  }

  Widget _experimentRow(AppState s, MlExperiment e, String? dataset, MlModel? model) {
    final z = context.z;
    final results = e.results;
    final name = model?.modelName ?? results?['best_model_name']?.toString();
    final testScore = model?.testScore ?? results?['best_test_metric_value'];
    final validationScore = model?.validationScore ?? results?['best_metric_value'];
    final score = testScore is num ? testScore : validationScore is num ? validationScore : null;
    final metric = model?.primaryMetric ?? e.primaryMetric ?? results?['primary_metric']?.toString() ?? 'Score';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: 12, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(e.name, style: heading(16, color: z.text)),
          Pill(e.status, tone: switch (e.status) {
            'Completed' => Tone.success,
            'Failed' => Tone.error,
            'AwaitingApproval' => Tone.warn,
            _ => Tone.info,
          }),
        ]),
        const SizedBox(height: 6),
        Text([
          if (dataset != null) dataset,
          if (e.taskType != null) e.taskType!,
          if (name != null && name.isNotEmpty) name,
          if (score != null) '$metric ${fmtNum(score, decimals: 4)} (${testScore is num ? 'test' : 'validation'})',
          if (e.createdAt != null) fmtDate(e.createdAt),
        ].join(' · '), style: TextStyle(color: z.textMuted, height: 1.5)),
        const SizedBox(height: 6),
        ZLink('View details', onTap: () => s.openExperiments(datasetId: e.datasetId, experimentId: e.id)),
      ]),
    );
  }

  Widget _workflow(AppState s) {
    const steps = [
      ('Upload Dataset', 'Import a supported dataset and preview its structure.'),
      ('Dataset Assessment', 'Review detected types, missing values, duplicates, and suggested ML tasks.'),
      ('Experiment Planning', 'Define an objective, review the proposed target and preprocessing, and confirm the plan when prompted.'),
      ('Model Training & Evaluation', 'Track training progress and compare candidate models using their evaluation metrics.'),
      ('Model Export', 'Review saved artifacts and download available model bundles.'),
    ];
    return ZCard(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const SectionHeader('AutoML workflow'),
      const SizedBox(height: 8),
      for (final (index, step) in steps.indexed)
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: CircleAvatar(radius: 14, child: Text('${index + 1}')),
          title: Text(step.$1),
          subtitle: Text(step.$2),
          onTap: switch (index) {
            0 => () => s.go(AppRoute.upload),
            1 => () => s.go(s.currentDatasetId == null ? AppRoute.upload : AppRoute.profile),
            4 => () => s.go(AppRoute.models),
            _ => () => s.openExperiments(),
          },
        ),
    ]));
  }
}
