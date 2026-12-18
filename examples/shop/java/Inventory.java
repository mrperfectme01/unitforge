public class Inventory {
    public static int restockAmount(int onHand, int target) {
        return Math.max(0, target - onHand);
    }

    public static boolean isLowStock(int onHand, int threshold) {
        return onHand < threshold;
    }

    public static double stockValue(int units, double unitCost) {
        if (units < 0) {
            throw new IllegalArgumentException("units must be >= 0");
        }
        return units * unitCost;
    }
}
