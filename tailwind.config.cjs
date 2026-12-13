// Public pages use the four "tim*" themes (set on <html data-theme>, chosen by the reader and kept in
// localStorage). The admin keeps daisyUI's stock "dark" theme.
const shared = {
    primary: '#10b981', 'primary-content': '#03140d',
    secondary: '#06b6d4', 'secondary-content': '#021418',
    accent: '#fbbf24', 'accent-content': '#1c1303',
    info: '#38bdf8', success: '#34d399', warning: '#f59e0b', error: '#f43f5e',
    '--rounded-box': '1rem', '--rounded-btn': '0.75rem', '--rounded-badge': '0.5rem',
    '--btn-text-case': 'none', '--animation-btn': '0.15s', '--animation-input': '0.15s',
};

module.exports = {
    content: ['./app/templates/**/*.html', './app/static/js/app.js', './app/static/js/site.js', './app/static/js/lookup.js'],
    darkMode: 'class',
    theme: {
        extend: {
            fontFamily: {
                sans: ['"Be Vietnam Pro"', '"Plus Jakarta Sans"', 'sans-serif'],
                heading: ['"Plus Jakarta Sans"', '"Be Vietnam Pro"', 'sans-serif'],
                serif: ['"Lora"', '"Literata"', '"Merriweather"', 'serif'],
                mono: ['"JetBrains Mono"', 'monospace'],
            },
        },
    },
    plugins: [require('daisyui')],
    daisyui: {
        themes: [
            'dark',
            { tim: { ...shared, 'color-scheme': 'dark', neutral: '#1e293b', 'neutral-content': '#e2e8f0',
                     'base-100': '#0b1120', 'base-200': '#111a2e', 'base-300': '#1c2840', 'base-content': '#e5ecf5' } },
            { 'tim-black': { ...shared, 'color-scheme': 'dark', neutral: '#171717', 'neutral-content': '#d4d4d4',
                     'base-100': '#000000', 'base-200': '#0c0c0e', 'base-300': '#1a1a1e', 'base-content': '#d6d6d6' } },
            { 'tim-sepia': { ...shared, primary: '#0f8a63', 'primary-content': '#fbf5e9', 'color-scheme': 'light',
                     neutral: '#5b4636', 'neutral-content': '#fbf5e9',
                     'base-100': '#f4ecd8', 'base-200': '#fbf5e9', 'base-300': '#e6d9bc', 'base-content': '#3b2c1e' } },
            { 'tim-light': { ...shared, primary: '#059669', 'primary-content': '#ffffff', 'color-scheme': 'light',
                     neutral: '#334155', 'neutral-content': '#f8fafc',
                     'base-100': '#f3f5f9', 'base-200': '#ffffff', 'base-300': '#e2e8f0', 'base-content': '#0f172a' } },
        ],
        logs: false,
    },
};
