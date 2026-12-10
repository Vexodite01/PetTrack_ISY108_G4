/** Tailwind CSS 3.4 configuration - same theme as the PetTrack V3.1 pages (CDN config). */
module.exports = {
  content: ['./templates/**/*.html', './templates/**/*.svg', './static/js/**/*.js'],
  theme: {
    extend: {
      fontFamily: { sans: ['"DM Sans"', 'ui-sans-serif', 'system-ui', 'sans-serif'] },
      colors: {
        brand: { DEFAULT: '#FFBB01', dark: '#D99F00', soft: '#FFF6D9' },
        ink: '#1E1F22',
        navy: '#25314C',
        muted: '#7A7F8A',
        surface: '#F7F8FA',
        line: '#ECEEF1',
        frame: '#000000',
        chart: '#04091E',
        logout: '#FB3F41',
        warning: '#926A08',
        success: { DEFAULT: '#1F8E52', soft: '#E5F6EC' },
        danger: { DEFAULT: '#D9383A', soft: '#FFE8E8' },
        approved: { DEFAULT: '#005DF4', soft: '#D1E2FF' },
        depleted: '#C6C8CD'
      },
      boxShadow: { card: '0px 4px 20px 0px rgba(0,0,0,0.03)' }
    }
  },
  plugins: []
};
