import { useId } from "react";

export type DessqLogoVariant =
  | "mark"
  | "wordmark"
  | "horizontal"
  | "stacked"
  | "app-icon";

export type DessqLogoTone = "dark" | "light" | "mono" | "accent" | "auto";

export interface DessqMascotMarkProps {
  /** Color treatment. "dark" = ivory for dark grounds; "light" = ink for light grounds; "auto" = follows --el-ink. */
  tone?: DessqLogoTone;
  /** Pixel height/width (square). Defaults to 32. */
  size?: number;
  /** Optional simplified optical geometry for <= 20px favicon/tiny UI slots. */
  opticalSmall?: boolean;
  className?: string;
  title?: string;
}

export interface DessqLogoProps {
  variant?: DessqLogoVariant;
  tone?: DessqLogoTone;
  /** Height in pixels (width scales proportionally to preserve lockup aspect ratio). */
  size?: number;
  className?: string;
  title?: string;
}

const VIEWBOX_BY_VARIANT: Record<DessqLogoVariant, { w: number; h: number }> = {
  mark: { w: 256, h: 256 },
  "app-icon": { w: 256, h: 256 },
  wordmark: { w: 580, h: 256 },
  horizontal: { w: 800, h: 256 },
  stacked: { w: 420, h: 340 },
};

// Outlined vector paths derived from SIL OFL 1.1 Fraunces Soft Wonk (custom tight optical kerning).
// Dark-ground variant (wght 715) is slimmed slightly vs light-ground (wght 755) to counter irradiation.
const WORDMARK_DARK_PATHS = [
  "M0 118.2Q0 112.4 5.4 109.7L8.7 108.3Q11 107.3 12.4 105.7Q13.8 104 13.8 100.6V25.4Q13.8 22 12.4 20.3Q11 18.7 8.7 17.7L5.4 16.3Q0 13.6 0 7.8Q0 4.2 2.2 2.1Q4.5 0 8.9 0H59.4Q76.1 0 89.7 4.9Q103.4 9.9 113.2 18.9Q123 27.9 128.3 40.2Q133.6 52.5 133.6 67.2Q133.6 84.1 125.6 97.4Q117.7 110.7 102.9 118.3Q88.2 126 67.8 126H8.9Q4.4 126 2.2 123.9Q0 121.8 0 118.2ZM64.6 109.8Q74.2 109.8 81.6 104.9Q89 100.1 93.2 90.4Q97.4 80.8 97.4 66.3Q97.4 55.2 94.6 46Q91.7 36.8 86.4 30.1Q81 23.5 73.5 19.8Q65.9 16.2 56.4 16.2H48.9V97.1Q48.9 103.8 52 106.8Q55.1 109.8 61.1 109.8Z",
  "M227.8 71Q227.8 77.8 223.8 81.4Q219.8 85 212.5 85H160.9V74.9H190.1Q196 74.9 196 69.2Q196 61.4 192.4 57.4Q188.9 53.5 183.8 53.5Q179.7 53.5 176.4 55.8Q173 58.2 171.1 62.8Q169.1 67.5 169.1 74.8Q169.1 90.4 176.6 98.2Q184 106 196.3 106Q202.8 106 208.4 103.5Q214 101 217.8 97Q219.9 95.1 221.2 94.4Q222.5 93.7 223.7 93.8Q225.2 93.9 226.4 95Q227.6 96.2 227.6 98.9Q227.5 106.6 222.5 113.3Q217.5 120 208.4 124.2Q199.4 128.3 187.1 128.3Q173 128.3 162.6 122.8Q152.1 117.3 146.4 107.4Q140.7 97.5 140.7 84.5Q140.7 71.2 146.2 60.7Q151.8 50.2 162.4 44.2Q173.1 38.2 188.3 38.2Q200.5 38.2 209.3 42.6Q218.2 47 223 54.5Q227.8 61.9 227.8 71Z",
  "M276.7 115.5Q281.9 115.5 284.5 113.3Q287 111.1 287 108.1Q287 105.9 285.7 104.2Q284.5 102.5 282.1 101.3Q279.8 100 276.5 99.3Q262.6 96.3 254 91.9Q245.3 87.6 241.3 81.5Q237.3 75.5 237.3 67.5Q237.3 54.2 246.5 46.2Q255.7 38.2 274.5 38.2Q280 38.2 283.9 39.2Q287.9 40.2 290.7 41.2Q293.5 42.2 295.4 42.2Q297.1 42.2 298.4 41.1Q299.6 40.1 300.9 39Q302.1 38 304 38Q306.6 38 308.6 39.7Q310.7 41.3 312.2 45.3L315.7 55.2Q317.8 60.6 316.7 64.4Q315.5 68.1 312.3 69.3Q309.1 70.4 305.4 69.2Q301.7 67.9 299 64.6Q296.1 60.5 292.7 57.4Q289.3 54.2 285.2 52.5Q281 50.8 275.9 50.8Q270.3 50.8 267.6 53.3Q265 55.8 265 59.6Q265 62.3 266.5 64.2Q268 66.2 271.1 67.5Q274.2 68.9 279.1 69.7Q291.3 71.5 299.2 75.5Q307.1 79.6 310.9 85.8Q314.7 92 314.7 100.2Q314.7 108.6 310.1 114.9Q305.5 121.2 297.3 124.7Q289.1 128.3 278.4 128.3Q271.4 128.3 267.2 127.2Q262.9 126.2 260.7 125.2Q258.4 124.2 257.5 124.2Q255.8 124.2 254.4 125.2Q253.1 126.2 251.7 127.2Q250.3 128.3 248.5 128.3Q246.3 128.3 244.6 126.7Q242.9 125.1 241.9 121.4L239.3 109.7Q238.3 105.3 239 101.7Q239.8 98.1 243.2 97.2Q246 96.4 249 98Q251.9 99.5 254.5 103.1Q258.6 109.1 264.3 112.3Q269.9 115.5 276.7 115.5Z",
  "M366.5 115.5Q371.7 115.5 374.3 113.3Q376.8 111.1 376.8 108.1Q376.8 105.9 375.6 104.2Q374.3 102.5 371.9 101.3Q369.6 100 366.3 99.3Q352.4 96.3 343.8 91.9Q335.1 87.6 331.1 81.5Q327.1 75.5 327.1 67.5Q327.1 54.2 336.3 46.2Q345.5 38.2 364.4 38.2Q369.8 38.2 373.8 39.2Q377.7 40.2 380.5 41.2Q383.3 42.2 385.2 42.2Q387 42.2 388.2 41.1Q389.4 40.1 390.7 39Q392 38 393.8 38Q396.4 38 398.5 39.7Q400.5 41.3 402 45.3L405.5 55.2Q407.6 60.6 406.5 64.4Q405.4 68.1 402.1 69.3Q398.9 70.4 395.2 69.2Q391.5 67.9 388.9 64.6Q385.9 60.5 382.5 57.4Q379.1 54.2 375 52.5Q370.8 50.8 365.7 50.8Q360.1 50.8 357.5 53.3Q354.8 55.8 354.8 59.6Q354.8 62.3 356.3 64.2Q357.8 66.2 360.9 67.5Q364 68.9 368.9 69.7Q381.1 71.5 389 75.5Q396.9 79.6 400.7 85.8Q404.5 92 404.5 100.2Q404.5 108.6 399.9 114.9Q395.3 121.2 387.1 124.7Q378.9 128.3 368.2 128.3Q361.2 128.3 357 127.2Q352.7 126.2 350.5 125.2Q348.3 124.2 347.4 124.2Q345.6 124.2 344.3 125.2Q342.9 126.2 341.5 127.2Q340.1 128.3 338.3 128.3Q336.2 128.3 334.4 126.7Q332.7 125.1 331.8 121.4L329.1 109.7Q328.1 105.3 328.9 101.7Q329.6 98.1 333 97.2Q335.8 96.4 338.8 98Q341.7 99.5 344.3 103.1Q348.4 109.1 354.1 112.3Q359.7 115.5 366.5 115.5Z",
  "M475.6 167.9Q472.2 167.9 470.2 166.2Q468.2 164.4 468.2 161.3Q468.2 158.9 469.3 157.3Q470.4 155.6 472.5 154.4L475 153.5Q476.4 152.7 477.2 151Q477.9 149.4 477.9 145.2V47.5L490.2 41.7Q494.2 40.2 497.5 39.2Q500.8 38.1 504.1 38.1Q506.7 38.1 508.3 39.6Q509.8 41.1 509.8 44.1L509.8 145.2Q509.8 149.4 510.6 151Q511.4 152.6 512.8 153.5L514.6 154.4Q516.7 155.7 517.8 157.3Q518.9 158.9 518.9 161.3Q518.9 164.4 516.9 166.2Q515 167.9 511.5 167.9ZM489.3 102.8Q482.1 114.7 472.6 121.5Q463.2 128.4 451.3 128.4Q440.7 128.4 432.4 123Q424.1 117.5 419.3 108Q414.5 98.4 414.5 85.9Q414.5 71.4 420.3 60.7Q426.1 50 436.1 44.1Q446.2 38.2 458.7 38.2Q469.5 38.2 477.7 43.1Q485.9 48 491.4 57.4L482.9 68Q479.3 60.8 474.8 57.8Q470.2 54.8 465 54.8Q460 54.8 456 58Q452.1 61.1 449.8 67.3Q447.5 73.4 447.5 82.3Q447.5 91.4 449.9 97.4Q452.3 103.4 456.5 106.5Q460.6 109.5 465.8 109.5Q471.3 109.5 475.9 106.1Q480.5 102.8 483.9 96Z",
];

const WORDMARK_LIGHT_PATHS = [
  "M0 117.9Q0 111.9 5.5 109.2L8.7 107.7Q11 106.7 12.3 105.1Q13.7 103.4 13.7 100V26Q13.7 22.6 12.3 20.9Q11 19.3 8.7 18.3L5.5 16.8Q0 14.1 0 8.1Q0 4.4 2.3 2.2Q4.6 0 9.2 0H60.4Q77.1 0 90.7 4.9Q104.3 9.9 114.2 18.9Q124 27.9 129.3 40.2Q134.5 52.5 134.5 67.3Q134.5 84.2 126.6 97.5Q118.6 110.7 103.9 118.4Q89.1 126 68.8 126H9.2Q4.5 126 2.3 123.8Q0 121.6 0 117.9ZM65.5 109.2Q74.6 109.2 81.7 104.5Q88.8 99.8 92.9 90.3Q97 80.7 97 66.4Q97 55.4 94.2 46.2Q91.5 37.1 86.3 30.5Q81.2 23.9 73.8 20.3Q66.5 16.8 57.3 16.8H50.2V96.3Q50.2 103.2 53.3 106.2Q56.4 109.2 62.5 109.2Z",
  "M229.1 70.9Q229.1 77.8 225.1 81.5Q221 85.2 213.6 85.2H162.3V74.8H190.3Q196.2 74.8 196.2 69Q196.2 61.4 192.8 57.6Q189.4 53.8 184.6 53.8Q180.8 53.8 177.6 56Q174.5 58.2 172.6 62.7Q170.8 67.3 170.8 74.3Q170.8 89.8 178.1 97.5Q185.5 105.3 197.6 105.3Q203.9 105.3 209.4 102.9Q214.9 100.6 218.9 96.7Q221.1 94.8 222.4 94Q223.7 93.3 225 93.4Q226.5 93.5 227.7 94.7Q228.9 95.9 228.9 98.7Q228.9 106.4 223.8 113.2Q218.8 119.9 209.6 124.2Q200.5 128.4 188.1 128.4Q173.9 128.4 163.3 122.8Q152.8 117.3 147 107.4Q141.3 97.5 141.3 84.5Q141.3 71.1 146.8 60.6Q152.4 50.1 163.2 44Q173.9 38 189.3 38Q201.6 38 210.6 42.4Q219.5 46.9 224.3 54.3Q229.1 61.8 229.1 70.9Z",
  "M278.1 115.2Q283.2 115.2 285.7 113.1Q288.1 111 288.1 108.1Q288.1 106.1 287 104.5Q285.8 102.9 283.6 101.7Q281.4 100.5 278.2 99.8Q264 96.8 255.2 92.4Q246.5 87.9 242.4 81.8Q238.4 75.7 238.4 67.7Q238.4 54.2 247.7 46.1Q257.1 38 276.2 38Q281.6 38 285.6 39Q289.6 40 292.4 41Q295.2 42 297.1 42Q299 42 300.2 40.9Q301.5 39.9 302.8 38.8Q304.1 37.8 306 37.8Q308.6 37.8 310.7 39.5Q312.8 41.2 314.3 45.3L317.8 54.8Q319.9 60.4 318.8 64.2Q317.6 68.1 314.3 69.3Q310.9 70.5 307.1 69.2Q303.2 68 300.5 64.6Q297.6 60.6 294.2 57.5Q290.9 54.4 286.8 52.7Q282.8 50.9 277.7 50.9Q272.3 50.9 269.7 53.4Q267.1 55.8 267.1 59.4Q267.1 62 268.6 63.9Q270 65.7 273 67Q276 68.3 280.8 69.1Q293.3 70.9 301.2 75Q309.2 79.1 313.1 85.4Q316.9 91.7 316.9 99.9Q316.9 108.4 312.2 114.8Q307.4 121.1 299.1 124.7Q290.8 128.3 279.9 128.3Q272.9 128.3 268.6 127.3Q264.4 126.3 262.1 125.3Q259.9 124.2 259 124.2Q257.2 124.2 255.8 125.3Q254.4 126.3 253 127.3Q251.5 128.3 249.7 128.3Q247.5 128.3 245.7 126.7Q243.9 125.1 243 121.2L240.4 109.9Q239.3 105.3 240.2 101.6Q241 98 244.5 97Q247.3 96.2 250.4 97.8Q253.4 99.4 256.1 103Q260.3 108.9 265.9 112Q271.5 115.2 278.1 115.2Z",
  "M368.7 115.2Q373.8 115.2 376.3 113.1Q378.8 111 378.8 108.1Q378.8 106.1 377.6 104.5Q376.4 102.9 374.2 101.7Q372 100.5 368.9 99.8Q354.6 96.8 345.9 92.4Q337.1 87.9 333.1 81.8Q329 75.7 329 67.7Q329 54.2 338.4 46.1Q347.7 38 366.9 38Q372.3 38 376.3 39Q380.3 40 383.1 41Q385.9 42 387.8 42Q389.6 42 390.8 40.9Q392.1 39.9 393.4 38.8Q394.7 37.8 396.6 37.8Q399.2 37.8 401.3 39.5Q403.5 41.2 405 45.3L408.4 54.8Q410.5 60.4 409.4 64.2Q408.2 68.1 404.9 69.3Q401.6 70.5 397.7 69.2Q393.9 68 391.1 64.6Q388.2 60.6 384.9 57.5Q381.5 54.4 377.5 52.7Q373.4 50.9 368.3 50.9Q363 50.9 360.4 53.4Q357.8 55.8 357.8 59.4Q357.8 62 359.2 63.9Q360.6 65.7 363.6 67Q366.6 68.3 371.4 69.1Q383.9 70.9 391.9 75Q399.9 79.1 403.7 85.4Q407.5 91.7 407.5 99.9Q407.5 108.4 402.8 114.8Q398.1 121.1 389.7 124.7Q381.4 128.3 370.5 128.3Q363.5 128.3 359.2 127.3Q355 126.3 352.7 125.3Q350.5 124.2 349.6 124.2Q347.8 124.2 346.4 125.3Q345 126.3 343.6 127.3Q342.2 128.3 340.4 128.3Q338.1 128.3 336.4 126.7Q334.6 125.1 333.6 121.2L331 109.9Q330 105.3 330.8 101.6Q331.6 98 335.1 97Q338 96.2 341 97.8Q344.1 99.4 346.7 103Q350.9 108.9 356.5 112Q362.1 115.2 368.7 115.2Z",
  "M478.6 167.9Q475.2 167.9 473.1 166.1Q471.1 164.3 471.1 161.1Q471.1 158.6 472.2 156.9Q473.3 155.2 475.3 154L477.6 153.1Q479 152.2 479.7 150.6Q480.4 148.9 480.4 144.7V47.3L493.3 41.6Q497.4 40.1 500.9 39Q504.3 38 507.7 38Q510.4 38 512 39.5Q513.6 41.1 513.6 44.1L513.6 144.7Q513.6 148.9 514.3 150.5Q515.1 152.2 516.4 153.1L518.1 154Q520.2 155.3 521.3 156.9Q522.4 158.6 522.4 161.1Q522.4 164.3 520.4 166.1Q518.4 167.9 514.8 167.9ZM492.2 102.6Q484.9 114.6 475.4 121.5Q465.9 128.4 453.9 128.4Q443.3 128.4 435 123Q426.7 117.6 421.9 108Q417.1 98.4 417.1 85.8Q417.1 71.4 423 60.6Q428.8 49.8 438.9 43.9Q449 38 461.6 38Q472.4 38 480.5 42.8Q488.7 47.6 494.3 57L485.4 67.9Q481.9 60.9 477.6 58Q473.2 55.2 468.2 55.2Q463.4 55.2 459.6 58.3Q455.8 61.4 453.6 67.4Q451.5 73.4 451.5 82.1Q451.5 91.1 453.8 97Q456.1 103 460.1 105.9Q464.1 108.8 469.1 108.8Q474.4 108.8 478.8 105.6Q483.2 102.4 486.5 95.7Z",
];

function resolveHeadFill(tone: DessqLogoTone): string {
  switch (tone) {
    case "dark":
    case "accent":
      return "#fafaf9";
    case "light":
      return "#0c0a09";
    case "mono":
      return "currentColor";
    case "auto":
    default:
      return "var(--el-ink, currentColor)";
  }
}

function MascotGeometry({
  tone,
  gradientId,
  opticalSmall = false,
}: {
  tone: DessqLogoTone;
  gradientId: string;
  opticalSmall?: boolean;
}) {
  const headFill = resolveHeadFill(tone);
  const isAccent = tone === "accent";
  const bandFill = isAccent ? `url(#${gradientId})` : headFill;
  const earLeftFill = isAccent ? "#a7e5d3" : headFill;
  const earRightFill = isAccent ? "#f4c5a8" : headFill;
  const slim = tone === "dark" || tone === "accent" || tone === "auto";

  if (opticalSmall) {
    return (
      <>
        <path
          fill={bandFill}
          d="M 28 135 A 100 100 0 0 1 228 135 H 204 A 76 76 0 0 0 52 135 Z"
        />
        <rect x="20" y="111" width="32" height="72" rx="16" fill={earLeftFill} />
        <rect x="204" y="111" width="32" height="72" rx="16" fill={earRightFill} />
        <path
          fill={headFill}
          fillRule="evenodd"
          d="M 128 87 C 168 87, 188 111, 188 147 V 183 C 188 201, 176 211, 158 211 H 128 C 88 211, 68 187, 68 149 C 68 111, 88 87, 128 87 Z M 101 125 A 11 11 0 0 1 112 136 V 158 A 11 11 0 0 1 90 158 V 136 A 11 11 0 0 1 101 125 Z M 155 125 A 11 11 0 0 1 166 136 V 158 A 11 11 0 0 1 144 158 V 136 A 11 11 0 0 1 155 125 Z"
        />
      </>
    );
  }

  if (slim) {
    return (
      <>
        <path
          fill={bandFill}
          d="M 37 137 A 91 91 0 0 1 219 137 H 201 A 73 73 0 0 0 55 137 Z"
        />
        <rect x="31" y="116" width="26" height="66" rx="13" fill={earLeftFill} />
        <rect x="199" y="116" width="26" height="66" rx="13" fill={earRightFill} />
        <path
          fill={headFill}
          fillRule="evenodd"
          d="M 128 92 C 165 92, 185 114, 185 149 V 183 C 185 200, 173 210, 156 210 H 128 C 91 210, 71 188, 71 151 C 71 114, 91 92, 128 92 Z M 102 130 A 9.5 9.5 0 0 1 111.5 139.5 V 156.5 A 9.5 9.5 0 0 1 92.5 156.5 V 139.5 A 9.5 9.5 0 0 1 102 130 Z M 154 130 A 9.5 9.5 0 0 1 163.5 139.5 V 156.5 A 9.5 9.5 0 0 1 144.5 156.5 V 139.5 A 9.5 9.5 0 0 1 154 130 Z"
        />
      </>
    );
  }

  return (
    <>
      <path
        fill={bandFill}
        d="M 36 137 A 92 92 0 0 1 220 137 H 200 A 72 72 0 0 0 56 137 Z"
      />
      <rect x="30" y="115" width="28" height="68" rx="14" fill={earLeftFill} />
      <rect x="198" y="115" width="28" height="68" rx="14" fill={earRightFill} />
      <path
        fill={headFill}
        fillRule="evenodd"
        d="M 128 91 C 166 91, 186 113, 186 149 V 183 C 186 201, 174 211, 156 211 H 128 C 90 211, 70 189, 70 151 C 70 113, 90 91, 128 91 Z M 102 131 A 9 9 0 0 1 111 140 V 156 A 9 9 0 0 1 93 156 V 140 A 9 9 0 0 1 102 131 Z M 154 131 A 9 9 0 0 1 163 140 V 156 A 9 9 0 0 1 145 156 V 140 A 9 9 0 0 1 154 131 Z"
      />
    </>
  );
}

function WordmarkGeometry({ fill, slim }: { fill: string; slim: boolean }) {
  const paths = slim ? WORDMARK_DARK_PATHS : WORDMARK_LIGHT_PATHS;
  return (
    <g fill={fill}>
      {paths.map((d, i) => (
        <path key={i} d={d} />
      ))}
    </g>
  );
}

function PastelGradientDef({ id }: { id: string }) {
  return (
    <linearGradient
      id={id}
      x1="44"
      y1="137"
      x2="212"
      y2="137"
      gradientUnits="userSpaceOnUse"
    >
      <stop offset="0%" stopColor="#a7e5d3" />
      <stop offset="34%" stopColor="#a8c8e8" />
      <stop offset="67%" stopColor="#c8b8e0" />
      <stop offset="100%" stopColor="#f4c5a8" />
    </linearGradient>
  );
}

/**
 * Standalone inline SVG mascot mark for Dessq.
 * Responds automatically to CSS theme tokens (--el-ink) when tone="auto".
 */
export function DessqMascotMark({
  tone = "auto",
  size = 32,
  opticalSmall,
  className = "",
  title = "Dessq",
}: DessqMascotMarkProps) {
  const uid = useId().replace(/:/g, "");
  const gradId = `dessq-pastel-${uid}`;
  const useSmall = opticalSmall ?? size <= 20;

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 256 256"
      width={size}
      height={size}
      className={`shrink-0 ${className}`.trim()}
      role="img"
      aria-label={title}
    >
      <title>{title}</title>
      {tone === "accent" && (
        <defs>
          <PastelGradientDef id={gradId} />
        </defs>
      )}
      <MascotGeometry tone={tone} gradientId={gradId} opticalSmall={useSmall} />
    </svg>
  );
}

/**
 * Unified Dessq brand logo component supporting mascot mark, bold artistic vector wordmark,
 * horizontal & stacked lockups, and rounded-square app-icon tiles.
 */
export function DessqLogo({
  variant = "horizontal",
  tone = "auto",
  size = 28,
  className = "",
  title = "Dessq",
}: DessqLogoProps) {
  const uid = useId().replace(/:/g, "");
  const gradId = `dessq-logo-grad-${uid}`;
  const glowMintId = `dessq-glow-mint-${uid}`;
  const glowLavId = `dessq-glow-lav-${uid}`;
  const glowPeachId = `dessq-glow-peach-${uid}`;
  const clipId = `dessq-tile-clip-${uid}`;

  const vb = VIEWBOX_BY_VARIANT[variant];
  const height = size;
  const width = Math.round((vb.w / vb.h) * height);
  const wordmarkFill =
    tone === "accent"
      ? "var(--el-ink, #fafaf9)"
      : resolveHeadFill(tone);
  const slimWordmark = tone === "dark" || tone === "accent" || tone === "auto";
  const wmDx = slimWordmark ? 30.6 : 28.8;
  const wmDy = slimWordmark ? 42.0 : 42.0;
  const hzY = slimWordmark ? 51.1 : 51.1;
  const stX = slimWordmark ? 49.2 : 48.0;

  if (variant === "mark") {
    return (
      <DessqMascotMark
        tone={tone}
        size={size}
        className={className}
        title={title}
      />
    );
  }

  if (variant === "app-icon") {
    const isLight = tone === "light";
    const isAccent = tone === "accent";
    const isAuto = tone === "auto";
    const tileBg = isLight
      ? "#ffffff"
      : isAccent
        ? "#0c0a09"
        : isAuto
          ? "var(--el-surface-card, #1c1917)"
          : tone === "mono"
            ? "transparent"
            : "#1c1917";
    const tileStroke = isLight
      ? "#e7e5e4"
      : isAuto
        ? "var(--el-hairline, #292524)"
        : tone === "mono"
          ? "currentColor"
          : "#292524";

    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 256 256"
        width={width}
        height={height}
        className={`shrink-0 ${className}`.trim()}
        role="img"
        aria-label={title}
      >
        <title>{title}</title>
        {isAccent && (
          <defs>
            <radialGradient id={glowMintId} cx="0.18" cy="0.18" r="0.72">
              <stop offset="0%" stopColor="#a7e5d3" stopOpacity="0.34" />
              <stop offset="100%" stopColor="#0c0a09" stopOpacity="0" />
            </radialGradient>
            <radialGradient id={glowLavId} cx="0.86" cy="0.22" r="0.68">
              <stop offset="0%" stopColor="#c8b8e0" stopOpacity="0.32" />
              <stop offset="100%" stopColor="#0c0a09" stopOpacity="0" />
            </radialGradient>
            <radialGradient id={glowPeachId} cx="0.78" cy="0.88" r="0.66">
              <stop offset="0%" stopColor="#f4c5a8" stopOpacity="0.28" />
              <stop offset="100%" stopColor="#0c0a09" stopOpacity="0" />
            </radialGradient>
            <PastelGradientDef id={gradId} />
            <clipPath id={clipId}>
              <rect x="0" y="0" width="256" height="256" rx="56" />
            </clipPath>
          </defs>
        )}
        {isAccent ? (
          <g clipPath={`url(#${clipId})`}>
            <rect x="0" y="0" width="256" height="256" fill={tileBg} />
            <rect x="0" y="0" width="256" height="256" fill={`url(#${glowMintId})`} />
            <rect x="0" y="0" width="256" height="256" fill={`url(#${glowLavId})`} />
            <rect x="0" y="0" width="256" height="256" fill={`url(#${glowPeachId})`} />
          </g>
        ) : (
          <rect x="0" y="0" width="256" height="256" rx="56" fill={tileBg} />
        )}
        <rect
          x="2"
          y="2"
          width="252"
          height="252"
          rx="54"
          fill="none"
          stroke={tileStroke}
          strokeWidth={tone === "mono" ? 10 : 4}
        />
        <g transform="translate(30.72, 28) scale(0.76)">
          <MascotGeometry
            tone={tone}
            gradientId={gradId}
            opticalSmall={size <= 24}
          />
        </g>
      </svg>
    );
  }

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox={`0 0 ${vb.w} ${vb.h}`}
      width={width}
      height={height}
      className={`shrink-0 ${className}`.trim()}
      role="img"
      aria-label={title}
    >
      <title>{title}</title>
      {tone === "accent" && (
        <defs>
          <PastelGradientDef id={gradId} />
        </defs>
      )}
      {variant === "wordmark" && (
        <g transform={`translate(${wmDx}, ${wmDy})`}>
          <WordmarkGeometry fill={wordmarkFill} slim={slimWordmark} />
        </g>
      )}
      {variant === "horizontal" && (
        <>
          <g transform="translate(10, 8) scale(0.9375)">
            <MascotGeometry
              tone={tone}
              gradientId={gradId}
              opticalSmall={size <= 22}
            />
          </g>
          <g transform={`translate(248, ${hzY}) scale(0.94)`}>
            <WordmarkGeometry fill={wordmarkFill} slim={slimWordmark} />
          </g>
        </>
      )}
      {variant === "stacked" && (
        <>
          <g transform="translate(114, 2) scale(0.75)">
            <MascotGeometry tone={tone} gradientId={gradId} />
          </g>
          <g transform={`translate(${stX}, 200) scale(0.62)`}>
            <WordmarkGeometry fill={wordmarkFill} slim={slimWordmark} />
          </g>
        </>
      )}
    </svg>
  );
}

export default DessqLogo;
