(function () {
  'use strict';

  var STORAGE_KEY = 'roshi-ftr-site-lang';
  var SUPPORTED_LOCALES = [
    { code: 'en', name: 'English', rtl: false },
    { code: 'es', name: 'Español', rtl: false },
    { code: 'fr', name: 'Français', rtl: false },
    { code: 'de', name: 'Deutsch', rtl: false },
    { code: 'pt', name: 'Português', rtl: false },
    { code: 'ar', name: 'العربية', rtl: true },
    { code: 'zh', name: '中文', rtl: false },
    { code: 'ja', name: '日本語', rtl: false },
    { code: 'hi', name: 'हिन्दी', rtl: false },
    { code: 'vi', name: 'Tiếng Việt', rtl: false }
  ];

  var LOCALE_SET = Object.create(null);
  SUPPORTED_LOCALES.forEach(function (entry) {
    LOCALE_SET[entry.code] = entry;
  });

  var TRANSLATIONS = {
    en: {
      skip_to_content: 'Skip to main content',
      nav_overview: 'Overview',
      nav_player: 'FTR Player Studio',
      nav_converter: 'Converter & Split',
      nav_transcription: 'Transcription',
      nav_tools: 'Tools & CLI',
      nav_privacy: 'Privacy & Hosting',
      lang_label: 'Language'
    },
    es: {
      skip_to_content: 'Saltar al contenido principal',
      nav_overview: 'Resumen',
      nav_player: 'Estudio FTR',
      nav_converter: 'Convertidor y división',
      nav_transcription: 'Transcripción',
      nav_tools: 'Herramientas y CLI',
      nav_privacy: 'Privacidad y alojamiento',
      lang_label: 'Idioma'
    },
    fr: {
      skip_to_content: 'Aller au contenu principal',
      nav_overview: 'Aperçu',
      nav_player: 'Studio FTR',
      nav_converter: 'Convertisseur',
      nav_transcription: 'Transcription',
      nav_tools: 'Outils et CLI',
      nav_privacy: 'Confidentialité',
      lang_label: 'Langue'
    },
    de: {
      skip_to_content: 'Direkt zum Hauptinhalt',
      nav_overview: 'Übersicht',
      nav_player: 'FTR Player Studio',
      nav_converter: 'Konverter & Aufteilung',
      nav_transcription: 'Transkription',
      nav_tools: 'Werkzeuge & CLI',
      nav_privacy: 'Datenschutz & Hosting',
      lang_label: 'Sprache'
    },
    pt: {
      skip_to_content: 'Ir para o conteúdo principal',
      nav_overview: 'Visão geral',
      nav_player: 'Estúdio FTR',
      nav_converter: 'Conversor e divisão',
      nav_transcription: 'Transcrição',
      nav_tools: 'Ferramentas e CLI',
      nav_privacy: 'Privacidade e hospedagem',
      lang_label: 'Idioma'
    },
    ar: {
      skip_to_content: 'انتقل إلى المحتوى الرئيسي',
      nav_overview: 'نظرة عامة',
      nav_player: 'استوديو FTR',
      nav_converter: 'التحويل والتقسيم',
      nav_transcription: 'النسخ الصوتي',
      nav_tools: 'الأدوات وCLI',
      nav_privacy: 'الخصوصية والاستضافة',
      lang_label: 'اللغة'
    },
    zh: {
      skip_to_content: '跳到主要内容',
      nav_overview: '概览',
      nav_player: 'FTR 播放器工作室',
      nav_converter: '转换与分轨',
      nav_transcription: '转录',
      nav_tools: '工具与 CLI',
      nav_privacy: '隐私与托管',
      lang_label: '语言'
    },
    ja: {
      skip_to_content: 'メインコンテンツへ移動',
      nav_overview: '概要',
      nav_player: 'FTR プレイヤースタジオ',
      nav_converter: '変換と分割',
      nav_transcription: '文字起こし',
      nav_tools: 'ツールと CLI',
      nav_privacy: 'プライバシーとホスト',
      lang_label: '言語'
    },
    hi: {
      skip_to_content: 'मुख्य सामग्री पर जाएं',
      nav_overview: 'अवलोकन',
      nav_player: 'FTR प्लेयर स्टूडियो',
      nav_converter: 'कनवर्टर और विभाजन',
      nav_transcription: 'प्रतिलेखन',
      nav_tools: 'टूल और CLI',
      nav_privacy: 'गोपनीयता और होस्टिंग',
      lang_label: 'भाषा'
    },
    vi: {
      skip_to_content: 'Chuyển đến nội dung chính',
      nav_overview: 'Tổng quan',
      nav_player: 'FTR Player Studio',
      nav_converter: 'Chuyển đổi & Tách kênh',
      nav_transcription: 'Chép lời',
      nav_tools: 'Công cụ & CLI',
      nav_privacy: 'Quyền riêng tư',
      lang_label: 'Ngôn ngữ'
    }
  };

  function normalizeLocaleTag(tag) {
    if (!tag || typeof tag !== 'string') return '';
    var trimmed = tag.trim();
    if (!trimmed) return '';
    if (typeof Intl !== 'undefined' && typeof Intl.Locale === 'function') {
      try {
        var parsed = new Intl.Locale(trimmed);
        if (parsed.language && LOCALE_SET[parsed.language]) {
          return parsed.language;
        }
      } catch (_err) {
        // Fall back to lightweight prefix split below.
      }
    }
    var base = trimmed.toLowerCase().split(/[-_]/)[0];
    return LOCALE_SET[base] ? base : '';
  }

  function resolveInitialLocale(opts) {
    var options = opts || {};
    var searchStr = typeof options.search === 'string'
      ? options.search
      : (typeof location !== 'undefined' && location.search ? location.search : '');
    if (searchStr && typeof URLSearchParams === 'function') {
      try {
        var params = new URLSearchParams(searchStr);
        var fromQuery = normalizeLocaleTag(params.get('lang') || '');
        if (fromQuery) return fromQuery;
      } catch (_err) {}
    }

    var fromStorage = '';
    if (typeof options.storageLang === 'string') {
      fromStorage = normalizeLocaleTag(options.storageLang);
    } else if (typeof localStorage !== 'undefined') {
      try {
        fromStorage = normalizeLocaleTag(localStorage.getItem(STORAGE_KEY) || '');
      } catch (_err) {}
    }
    if (fromStorage) return fromStorage;

    var candidates = [];
    if (Array.isArray(options.navigatorLanguages)) {
      candidates = options.navigatorLanguages;
    } else if (typeof navigator !== 'undefined') {
      if (Array.isArray(navigator.languages) && navigator.languages.length) {
        candidates = navigator.languages;
      } else if (navigator.language) {
        candidates = [navigator.language];
      }
    }
    for (var i = 0; i < candidates.length; i += 1) {
      var matched = normalizeLocaleTag(candidates[i]);
      if (matched) return matched;
    }
    return 'en';
  }

  function applyTranslations(doc, localeCode, announce) {
    var meta = LOCALE_SET[localeCode] || LOCALE_SET.en;
    var dict = TRANSLATIONS[meta.code] || TRANSLATIONS.en;
    var root = doc.documentElement;
    if (root) {
      root.setAttribute('lang', meta.code);
      root.setAttribute('dir', meta.rtl ? 'rtl' : 'ltr');
    }
    doc.querySelectorAll('[data-i18n]').forEach(function (el) {
      var key = el.getAttribute('data-i18n');
      if (key && Object.prototype.hasOwnProperty.call(dict, key)) {
        el.textContent = dict[key];
      }
    });
    var labelEl = doc.getElementById('site-lang-label');
    if (labelEl) labelEl.textContent = dict.lang_label;
    var selectEl = doc.getElementById('site-lang-select');
    if (selectEl) {
      selectEl.setAttribute('aria-label', dict.lang_label);
      if (selectEl.value !== meta.code) selectEl.value = meta.code;
    }
    if (announce) {
      var liveEl = doc.getElementById('site-live-status');
      if (liveEl) {
        liveEl.textContent = dict.lang_label + ': ' + meta.name;
      }
    }
  }

  function initSiteAccessibilityAndLocale() {
    if (typeof document === 'undefined') return;
    var doc = document;
    var cur = ((typeof location !== 'undefined' ? location.pathname : '').split('/').pop() || 'index.html').toLowerCase();

    doc.querySelectorAll('.nav-links a').forEach(function (a) {
      var href = (a.getAttribute('href') || '').toLowerCase();
      var isCurrent = href === cur || (cur === '' && href === 'index.html');
      a.classList.toggle('active', isCurrent);
      if (isCurrent) {
        a.setAttribute('aria-current', 'page');
      } else {
        a.removeAttribute('aria-current');
      }
    });

    var navLinks = doc.querySelector('.nav-links');
    if (navLinks && !doc.getElementById('site-lang-select')) {
      var wrap = doc.createElement('div');
      wrap.className = 'site-lang-wrap';

      var label = doc.createElement('label');
      label.id = 'site-lang-label';
      label.className = 'sr-only';
      label.setAttribute('for', 'site-lang-select');
      label.textContent = TRANSLATIONS.en.lang_label;

      var sel = doc.createElement('select');
      sel.id = 'site-lang-select';
      sel.className = 'site-lang-select';
      sel.setAttribute('aria-label', TRANSLATIONS.en.lang_label);

      SUPPORTED_LOCALES.forEach(function (entry) {
        var opt = doc.createElement('option');
        opt.value = entry.code;
        opt.textContent = entry.name;
        sel.appendChild(opt);
      });

      sel.addEventListener('change', function () {
        var next = normalizeLocaleTag(sel.value) || 'en';
        try {
          if (typeof localStorage !== 'undefined') localStorage.setItem(STORAGE_KEY, next);
        } catch (_err) {}
        applyTranslations(doc, next, true);
      });

      wrap.appendChild(label);
      wrap.appendChild(sel);
      navLinks.appendChild(wrap);
    }

    if (doc.body && !doc.getElementById('site-live-status')) {
      var live = doc.createElement('div');
      live.id = 'site-live-status';
      live.className = 'sr-only';
      live.setAttribute('role', 'status');
      live.setAttribute('aria-live', 'polite');
      doc.body.appendChild(live);
    }

    var initial = resolveInitialLocale();
    applyTranslations(doc, initial, false);
  }

  if (typeof globalThis !== 'undefined') {
    globalThis.RoshiFtrSiteI18n = {
      STORAGE_KEY: STORAGE_KEY,
      SUPPORTED_LOCALES: SUPPORTED_LOCALES,
      TRANSLATIONS: TRANSLATIONS,
      normalizeLocaleTag: normalizeLocaleTag,
      resolveInitialLocale: resolveInitialLocale
    };
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', initSiteAccessibilityAndLocale);
    } else {
      initSiteAccessibilityAndLocale();
    }
  }
})();
