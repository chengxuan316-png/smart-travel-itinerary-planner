import { categoryStyle } from '../data/categories';
import { useStopPhoto } from '../data/photos';
import { CategoryIcon } from './PlaceCard';

/** A round station sign: the place's photo, or its category icon on its tint. */
export function StopThumb({
  placeId,
  category,
  name,
  className = 'stop-thumb',
}: {
  placeId: string | null | undefined;
  category: string;
  name: string;
  className?: string;
}) {
  const photo = useStopPhoto(placeId);
  const style = categoryStyle(category);
  return (
    <span
      className={className}
      style={{ ['--tile' as string]: style.tint, ['--tile-ink' as string]: style.color }}
    >
      <CategoryIcon category={category} />
      {photo && <img src={photo.photo_uri} alt={name} loading="lazy" />}
    </span>
  );
}

/** Google asks for the photographer's name, linked, wherever their photo shows. */
export function PhotoCredit({ placeId }: { placeId: string | null | undefined }) {
  const photo = useStopPhoto(placeId);
  if (!photo?.author_name) return null;
  return (
    <span className="stop-credit">
      Photo:{' '}
      <a href={photo.author_uri ?? photo.maps_uri ?? undefined} target="_blank" rel="noopener noreferrer">
        {photo.author_name}
      </a>
    </span>
  );
}
