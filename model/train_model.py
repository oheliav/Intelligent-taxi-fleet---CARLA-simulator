import json
import os
import pandas as pd
import numpy as np
import xgboost as xgb
from sklearn.model_selection import train_test_split, cross_val_score
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.ensemble import RandomForestRegressor
import joblib
import glob
import warnings
warnings.filterwarnings("ignore")

def load_enhanced_data_only(features_dir="route_features"):
    """Load only files with enhanced features (ignore old basic files)"""
    
    if not os.path.exists(features_dir):
        print(f"Features directory '{features_dir}' not found!")
        return None
    
    json_files = glob.glob(os.path.join(features_dir, "route_*_features.json"))
    
    if not json_files:
        print(f"No route files found!")
        return None
    
    print(f"Found {len(json_files)} feature files")
    
    # Enhanced features to check for
    enhanced_features = [
        'congestion_score', 'vehicle_density_per_km', 'highway_ratio', 
        'urban_ratio', 'route_complexity_index', 'traffic_control_density'
    ]
    
    data_list = []
    old_files_skipped = 0
    
    for json_file in json_files:
        try:
            with open(json_file, 'r') as f:
                route_data = json.load(f)
            
            # Skip if no actual ride time
            if route_data.get('actual_ride_time') is None:
                continue
            
            # Check if file has enhanced features (skip old files)
            has_enhanced = sum(1 for feat in enhanced_features if feat in route_data)
            if has_enhanced < 3:  # Need at least 3 enhanced features
                old_files_skipped += 1
                continue
                
            # Extract features (focus on what actually correlates)
            features = {
                # Top correlating features from your analysis
                'total_distance': route_data.get('total_distance', 0),
                'traffic_lights': route_data.get('traffic_lights', 0),
                'junctions': route_data.get('junctions', 0),
                'stop_signs': route_data.get('stop_signs', 0),
                'left_turns': route_data.get('left_turns', 0),
                'right_turns': route_data.get('right_turns', 0),
                'total_turns': route_data.get('total_turns', 0),
                
                # Enhanced features that might help
                'congestion_score': route_data.get('congestion_score', 0.2),
                'vehicle_density_per_km': route_data.get('vehicle_density_per_km', 10.0),
                'route_complexity_index': route_data.get('route_complexity_index', 0.3),
                'traffic_control_density': route_data.get('traffic_control_density', 5.0),
                'highway_ratio': route_data.get('highway_ratio', 0.1),
                'urban_ratio': route_data.get('urban_ratio', 0.9),
                
                # Environmental (minimal)
                'weather_impact_score': route_data.get('weather_impact_score', 0),
                'is_night': route_data.get('is_night', 0),
                'is_rush_hour': route_data.get('is_rush_hour', 0),
                
                # Target
                'actual_ride_time': route_data.get('actual_ride_time', 0)
            }
            
            # Basic validation
            if features['actual_ride_time'] <= 0 or features['total_distance'] <= 0:
                continue
                
            # Fix missing values
            if features['total_turns'] == 0:
                features['total_turns'] = features['left_turns'] + features['right_turns']
            
            data_list.append(features)
            
        except Exception as e:
            continue
    
    print(f"Skipped {old_files_skipped} old files without enhanced features")
    
    if not data_list:
        print("No enhanced feature files found!")
        return None
    
    df = pd.DataFrame(data_list)
    
    # Conservative cleaning
    original_count = len(df)
    
    # Basic range filters
    df = df[df['actual_ride_time'] > 5]
    df = df[df['actual_ride_time'] < 300]
    df = df[df['total_distance'] > 100]
    df = df[df['total_distance'] < 2000]
    
    # Speed-based filtering (remove impossible routes)
    df['temp_speed'] = (df['total_distance'] / 1000) / (df['actual_ride_time'] / 3600)
    df = df[df['temp_speed'] > 5]   # Minimum 5 km/h
    df = df[df['temp_speed'] < 60]  # Maximum 60 km/h for city
    df = df.drop('temp_speed', axis=1)
    
    outliers_removed = original_count - len(df)
    print(f"Removed {outliers_removed} outlier routes")
    print(f"Enhanced dataset: {len(df)} routes")
    print(f"Ride time range: {df['actual_ride_time'].min():.1f} - {df['actual_ride_time'].max():.1f} seconds")
    
    return df

def create_simple_features(df):
    """Create simple, effective features - NO BROKEN PHYSICS"""
    
    # Distance-based features (strongest correlations)
    df['distance_km'] = df['total_distance'] / 1000.0
    
    # Obstacle density (normalize by distance)
    df['total_obstacles'] = df['traffic_lights'] + df['stop_signs'] + df['junctions']
    df['obstacles_per_km'] = df['total_obstacles'] / df['distance_km']
    df['traffic_lights_per_km'] = df['traffic_lights'] / df['distance_km']
    df['turns_per_km'] = df['total_turns'] / df['distance_km']
    
    # Simple interactions
    df['distance_x_complexity'] = df['distance_km'] * df['route_complexity_index']
    df['distance_x_congestion'] = df['distance_km'] * df['congestion_score']
    
    # Simple time estimates (no broken physics)
    df['time_estimate_20kmh'] = df['distance_km'] * 180  # 180 seconds per km at 20 km/h
    df['time_estimate_25kmh'] = df['distance_km'] * 144  # 144 seconds per km at 25 km/h
    
    return df

def analyze_clean_data(df):
    """Analyze the enhanced dataset"""
    
    print(f"\n=== ENHANCED DATA ANALYSIS ===")
    
    # Basic stats
    df['actual_speed_kmh'] = (df['total_distance'] / 1000) / (df['actual_ride_time'] / 3600)
    
    print(f"Enhanced dataset overview:")
    print(f"  Routes: {len(df)}")
    print(f"  Avg distance: {df['total_distance'].mean():.0f}m")
    print(f"  Avg actual time: {df['actual_ride_time'].mean():.1f}s")
    print(f"  Avg actual speed: {df['actual_speed_kmh'].mean():.1f} km/h")
    print(f"  Avg congestion score: {df['congestion_score'].mean():.2f}")
    print(f"  Avg complexity index: {df['route_complexity_index'].mean():.2f}")
    
    # Top correlations
    print(f"\nTop correlations with actual_ride_time:")
    correlations = []
    for col in df.columns:
        if col != 'actual_ride_time' and df[col].dtype in ['int64', 'float64']:
            corr = abs(df[col].corr(df['actual_ride_time']))
            if not pd.isna(corr):
                correlations.append((col, corr))
    
    correlations.sort(key=lambda x: x[1], reverse=True)
    for col, corr in correlations[:10]:
        print(f"  {col}: {corr:.3f}")
    
    return df

def train_clean_models(df):
    """Train models on clean enhanced data"""
    
    # Analyze first
    df = analyze_clean_data(df)
    
    # Create simple features
    df = create_simple_features(df)
    
    # Select best features based on correlations (back to 12 features)
    feature_cols = [
        'total_distance',           # Strongest correlation (0.727)
        'distance_km',              # Same info, different scale
        'traffic_lights',           # Strong correlation (0.632)
        'junctions',                # Strong correlation (0.583)
        'total_obstacles',          # Combined obstacles
        'obstacles_per_km',         # Normalized complexity
        'congestion_score',         # Enhanced feature
        'route_complexity_index',   # Enhanced feature
        'distance_x_complexity',    # Interaction
        'time_estimate_25kmh',      # Simple baseline
        'vehicle_density_per_km',   # Traffic density
        'weather_impact_score'      # Environmental
    ]
    
    X = df[feature_cols]
    y = df['actual_ride_time']
    
    print(f"\nTraining on enhanced data: {len(X)} samples, {len(feature_cols)} features")
    
    # Train/test split (bigger test set for more stable results)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.3, random_state=42  # 30% test instead of 25%
    )
    
    print(f"Train: {len(X_train)}, Test: {len(X_test)}")
    
    models = {}
    
    # 1. Random Forest (more trees, conservative)
    rf_model = RandomForestRegressor(
        n_estimators=200,         # More trees for stability
        max_depth=7,              # Slightly reduced depth
        min_samples_split=12,     # Reduced from 15
        min_samples_leaf=4,       # Reduced from 5
        max_features=0.8,         # Use 80% of features
        random_state=42
    )
    rf_model.fit(X_train, y_train)
    models['Random Forest'] = rf_model
    
    # 2. XGBoost (tuned to reduce overfitting but keep performance)
    xgb_model = xgb.XGBRegressor(
        n_estimators=120,         # Slightly more trees
        max_depth=4,              # Reduced from 5
        learning_rate=0.08,       # Reduced from 0.1
        subsample=0.85,           # Slightly increased
        colsample_bytree=0.85,    # Slightly increased
        reg_alpha=2.0,            # Doubled regularization
        reg_lambda=2.0,           # Doubled regularization
        min_child_weight=3,       # Added constraint
        random_state=42
    )
    xgb_model.fit(X_train, y_train)
    models['XGBoost'] = xgb_model
    
    # 3. Second XGBoost (different config for ensemble)
    xgb2_model = xgb.XGBRegressor(
        n_estimators=80,
        max_depth=6,
        learning_rate=0.05,       # Slower learning
        subsample=0.75,
        colsample_bytree=0.75,
        reg_alpha=3.0,            # Heavy regularization
        reg_lambda=3.0,
        min_child_weight=5,
        random_state=123          # Different seed
    )
    xgb2_model.fit(X_train, y_train)
    models['XGBoost_v2'] = xgb2_model
    
    # Evaluate models
    print(f"\n=== ENHANCED MODEL COMPARISON ===")
    
    best_model = None
    best_mae = float('inf')
    best_name = ''
    
    for name, model in models.items():
        # Predictions
        y_pred_train = model.predict(X_train)
        y_pred_test = model.predict(X_test)
        
        # Metrics
        train_mae = mean_absolute_error(y_train, y_pred_train)
        test_mae = mean_absolute_error(y_test, y_pred_test)
        test_r2 = r2_score(y_test, y_pred_test)
        overfitting = test_mae - train_mae
        
        # Cross-validation
        cv_scores = cross_val_score(model, X_train, y_train, cv=5, scoring='neg_mean_absolute_error')
        cv_mae = -cv_scores.mean()
        cv_std = cv_scores.std()
        
        print(f"\n{name}:")
        print(f"  Train MAE: {train_mae:.2f}s")
        print(f"  Test MAE: {test_mae:.2f}s")
        print(f"  Test R²: {test_r2:.3f}")
        print(f"  CV MAE: {cv_mae:.2f} ± {cv_std:.2f}s")
        print(f"  Overfitting: {overfitting:.2f}s")
        
        if test_mae < best_mae:
            best_mae = test_mae
            best_model = model
            best_name = name
    
    # 4. Try ensemble of all 3 models
    print(f"\n=== TESTING ENSEMBLE ===")
    rf_pred = rf_model.predict(X_test)
    xgb_pred = xgb_model.predict(X_test) 
    xgb2_pred = xgb2_model.predict(X_test)
    
    # Weighted ensemble 
    ensemble_pred = (rf_pred * 0.4 + xgb_pred * 0.35 + xgb2_pred * 0.25)
    ensemble_mae = mean_absolute_error(y_test, ensemble_pred)
    ensemble_r2 = r2_score(y_test, ensemble_pred)
    
    print(f"Ensemble (RF 40% + XGB 35% + XGB2 25%):")
    print(f"  Test MAE: {ensemble_mae:.2f}s")
    print(f"  Test R²: {ensemble_r2:.3f}")
    
    # Check if ensemble is best
    if ensemble_mae < best_mae:
        best_mae = ensemble_mae
        best_name = "Ensemble"
        # Create simple ensemble for saving
        class SimpleEnsemble:
            def __init__(self, rf, xgb1, xgb2):
                self.rf = rf
                self.xgb1 = xgb1 
                self.xgb2 = xgb2
            def predict(self, X):
                rf_pred = self.rf.predict(X)
                xgb1_pred = self.xgb1.predict(X)
                xgb2_pred = self.xgb2.predict(X)
                return rf_pred * 0.4 + xgb1_pred * 0.35 + xgb2_pred * 0.25
        
        best_model = SimpleEnsemble(rf_model, xgb_model, xgb2_model)
        y_pred_test = ensemble_pred
    else:
        y_pred_test = best_model.predict(X_test)
    
    print(f"\n🏆 Best model: {best_name} (MAE: {best_mae:.2f}s)")
    
    # Feature importance
    if hasattr(best_model, 'feature_importances_'):
        importance_df = pd.DataFrame({
            'feature': feature_cols,
            'importance': best_model.feature_importances_
        }).sort_values('importance', ascending=False)
        
        print(f"\n=== FEATURE IMPORTANCE ({best_name}) ===")
        for _, row in importance_df.iterrows():
            print(f"{row['feature']}: {row['importance']:.3f}")
    
    # Sample predictions
    y_pred_test = best_model.predict(X_test)
    print(f"\n=== SAMPLE PREDICTIONS ({best_name}) ===")
    for i in range(min(8, len(y_test))):
        actual = y_test.iloc[i]
        predicted = y_pred_test[i]
        error = abs(actual - predicted)
        print(f"Actual: {actual:.1f}s, Predicted: {predicted:.1f}s, Error: {error:.1f}s")
    
    return best_model, feature_cols

def main():
    """Train model on enhanced data only"""
    
    print("=== ENHANCED DATA ONLY ETA MODEL ===")
    
    # Load enhanced data only
    df = load_enhanced_data_only("route_features")
    if df is None or len(df) < 50:
        print("Not enough enhanced feature files!")
        return
    
    # Train clean model
    model, feature_cols = train_clean_models(df)
    
    # Save model
    model_data = {
        'model': model,
        'feature_columns': feature_cols,
        'model_type': 'enhanced_data_only'
    }
    
    try:
        joblib.dump(model_data, 'enhanced_eta_model.pkl')
        print(f"\nEnhanced model saved to 'enhanced_eta_model.pkl'")
    except Exception as e:
        print(f"Error saving model: {e}")

if __name__ == "__main__":
    main()